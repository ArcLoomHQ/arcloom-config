"""Local, append-only releases. Only trusted application code receives the publisher."""

from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from arcloom import RunControl

from .catalog import Catalog, canonical, digest, _key


class Conflict(ValueError):
    """The current generation, policy or component lock has changed."""


@dataclass(frozen=True)
class Comparison:
    """Aggregate validation counts produced by the application's independent evaluator."""

    suite: str
    before: int
    after: int
    total: int
    regressions: int

    def __post_init__(self):
        if not isinstance(self.suite, str) or not self.suite.strip():
            raise ValueError("A validation suite identity is required")
        if (any(type(v) is not int for v in (self.before, self.after, self.total, self.regressions))
                or self.total < 1 or not 0 <= self.before <= self.total or not 0 <= self.after <= self.total
                or not max(0, self.before - self.after) <= self.regressions <= min(self.before, self.total - self.after)):
            raise ValueError("Inconsistent paired scores")

    @property
    def eligible(self):
        return self.after > self.before and self.regressions == 0


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Releases:
    """Coordinate a single application on local SQLite across processes.

    A fresh assembly per lease keeps its resources alive through completion.
    The database, catalog, evaluator and callers of publish/restore are trusted.
    Bump policy whenever approval criteria, evaluation data or permissions change.
    """

    def __init__(self, path, catalog: Catalog, *, policy, evaluate, candidates=(), control=RunControl, trial_control=None):
        if not callable(evaluate) or not callable(control):
            raise TypeError("Expected evaluator and control factory")
        self.path = Path(path).resolve()
        self.catalog = catalog
        self.policy = _key(policy)
        self._evaluate = evaluate
        self._control = control
        self._trial_control = trial_control
        self._candidates = tuple(catalog.loads(canonical(doc)) for doc in candidates)
        if len(self._candidates) > 32 or len({digest(c) for c in self._candidates}) != len(self._candidates):
            raise ValueError("Use at most 32 distinct optimizer choices")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db(write=True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS releases (seq INTEGER PRIMARY KEY, id TEXT UNIQUE, body TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS reviews (seq INTEGER PRIMARY KEY, id TEXT UNIQUE, body TEXT)")

    @contextmanager
    def _db(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    @staticmethod
    def _read(db, release=None):
        if release is None:
            row = db.execute("SELECT body FROM releases ORDER BY seq DESC LIMIT 1").fetchone()
        else:
            row = db.execute("SELECT body FROM releases WHERE id=?", (_key(release),)).fetchone()
        if row is None:
            raise LookupError("Unknown release")
        return json.loads(row[0])

    @staticmethod
    def _expect(current, parent):
        if current["id"] != parent:
            raise Conflict("Stale parent. Refresh and compare again.")

    def _append(self, db, previous, lock, action, source=None):
        row = dict(generation=previous["generation"] + 1 if previous else 1,
                   parent=previous["id"] if previous else None, policy=self.policy, action=action,
                   source=source, created=_now(), lock=lock)
        row["id"] = digest([uuid4().hex, row])
        db.execute("INSERT INTO releases(id,body) VALUES (?,?)", (row["id"], canonical(row)))
        return row

    def start(self, initial):
        """Bootstrap an empty database once. Reopening never replaces the active plan."""
        with self._db() as db:
            if db.execute("SELECT 1 FROM releases LIMIT 1").fetchone():
                return self._read(db)
        lock = self.catalog.lock(initial)
        with self._db(write=True) as db:
            if db.execute("SELECT 1 FROM releases LIMIT 1").fetchone():
                return self._read(db)
            return self._append(db, None, lock, "initial")

    def current(self):
        with self._db() as db:
            return self._read(db)

    @contextmanager
    def lease(self, *, release=None):
        """Pin one plan. A trusted resume may request its original release explicitly."""
        with self._db() as db:
            snapshot = self._read(db, release)
        lock = snapshot["lock"]
        with self.catalog.open(lock["definition"], expected=lock) as app:
            yield snapshot, app

    def run(self, task, *, trace=None, release=None, **options):
        """Return (generation record, RunResult). Refresh authorization on every call."""
        with self.lease(release=release) as (snapshot, app):
            result = app.profile.build(trace).run(task, control=self._control(), **options)
            return snapshot, result

    def trial(self, document, task, *, trace=None):
        """Run an approved preset in the host's trial scope. Use read-only test fixtures."""
        if self._trial_control is None:
            raise PermissionError("Trial runs disabled")
        return self.catalog.run(document, task, trace=trace, control=self._trial_control())

    def _review(self, parent, document, actor):
        current = self.current()
        self._expect(current, parent)
        original = current["lock"]
        if document == original["definition"]:
            raise ValueError("No change")
        with self.catalog.open(original["definition"], expected=original) as old, self.catalog.open(document) as new:
            score = self._evaluate(old.profile, new.profile)
            if type(score) is not Comparison:
                raise TypeError("Expected a Comparison")
            body = dict(parent=parent, actor=actor, policy=self.policy, lock=new.lock,
                        score=asdict(score), eligible=score.eligible, created=_now())
        body["id"] = digest(body)
        return body

    def _save(self, parent, rows):
        with self._db(write=True) as db:
            self._expect(self._read(db), parent)
            db.executemany("INSERT OR IGNORE INTO reviews(id,body) VALUES (?,?)",
                           [(row["id"], canonical(row)) for row in rows])

    def propose(self, parent, document):
        """Evaluate a builder definition. No client-supplied score or approval is accepted."""
        row = self._review(parent, document, "builder")
        self._save(parent, [row])
        return row

    def optimize(self, parent):
        """Evaluate the host's finite search space. Never publish or read held-out cases."""
        current = self.current()
        self._expect(current, parent)
        rows = [self._review(parent, doc, "optimizer") for doc in self._candidates
                if doc != current["lock"]["definition"]]
        if len({(r["score"]["suite"], r["score"]["before"], r["score"]["total"]) for r in rows}) > 1:
            raise ValueError("Incomparable validation runs")
        self._save(parent, rows)
        eligible = [r for r in rows if r["eligible"]]
        best = max(eligible, key=lambda r: r["score"]["after"], default=None)
        return {"tested": len(rows), "best": best["id"] if best else None}

    @staticmethod
    def _restore_key(parent, target, policy):
        return digest(["restore", parent, target["id"], target["lock"], policy])

    def state(self):
        """Summarize history and pending reviews without recipes, data, traces or secrets."""
        with self._db() as db:
            active = self._read(db)
            history, reviews = [], []
            for body, in db.execute("SELECT body FROM releases ORDER BY seq DESC"):
                row = json.loads(body)
                lock = row.pop("lock")
                row.update(definition=lock["definition"], fingerprint=digest(lock))
                if row["id"] != active["id"]:
                    row["restore"] = self._restore_key(active["id"], dict(row, lock=lock), self.policy)
                history.append(row)
            for body, in db.execute("SELECT body FROM reviews ORDER BY seq DESC"):
                row = json.loads(body)
                if row["parent"] == active["id"] and row["policy"] == self.policy:
                    lock = row.pop("lock")
                    row.update(definition=lock["definition"], fingerprint=digest(lock))
                    reviews.append(row)
        return {"history": history, "reviews": reviews}

    def _activate(self, parent, lock, action, source, approval, approve):
        # Rebuild the exact reviewed lock. Never silently substitute a newer factory.
        self.catalog.lock(lock["definition"], expected=lock)
        with self._db(write=True) as db:
            current = self._read(db)
            self._expect(current, parent)
            if not callable(approve) or approve(approval) is not True:
                raise PermissionError("Independent approval required")
            return self._append(db, current, lock, action, source)

    def publish(self, review, *, approve):
        """Approve exactly this stored report. Concurrent writers cannot replace its parent."""
        with self._db() as db:
            stored = db.execute("SELECT body FROM reviews WHERE id=?", (_key(review),)).fetchone()
        if not stored:
            raise LookupError("Unknown review")
        row = json.loads(stored[0])
        if row.pop("id") != review or digest(row) != review or row["policy"] != self.policy:
            raise Conflict("Review changed or policy superseded")
        self._expect(self.current(), row["parent"])
        if not Comparison(**row["score"]).eligible:
            raise PermissionError("Rejected candidate")
        return self._activate(row["parent"], row["lock"], "publish", review, review, approve)

    def restore(self, parent, target, *, approve):
        """Revalidate a historical lock and append a new generation, including A -> B -> A."""
        with self._db() as db:
            self._expect(self._read(db), parent)
            previous = self._read(db, target)
        if target == parent:
            raise ValueError("Already active")
        key = self._restore_key(parent, previous, self.policy)
        return self._activate(parent, previous["lock"], "restore", target, key, approve)
