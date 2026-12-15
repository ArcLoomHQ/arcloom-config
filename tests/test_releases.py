from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from arcloom import Profile, RunControl, Stage
from arcloom.contracts import Reply, Task
from arcloom_config import Factory
from arcloom_config.catalog import Catalog, Preset
from arcloom_config.releases import Comparison, Conflict, Releases


class Answer:
    def __init__(self, name):
        self.name = name

    def step(self, run, stage):
        if stage.name == "start" and run.task.request == "pause":
            return Stage("ready", wait_for="resume")
        return Reply(self.name)


def better(old, new):
    return Comparison("suite-1", 1, 2, 2, 0)


def allow(receipt):
    return True


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "versions.sqlite"
        self.reg = {("profile", name): Profile(name, strategy=Answer(name)) for name in ("a", "b", "c")}
        self.presets = [Preset(n, "1", n, dict(schema=1, revision=n, profile=n)) for n in ("a", "b", "c")]
        self.catalog = Catalog(self.presets, registry=self.reg)
        self.a, self.b, self.c = [self.catalog.select(n, "1") for n in ("a", "b", "c")]
        self.system = self.build()
        self.initial = self.system.start(self.a)
        self.parent = self.initial["id"]
        self.task = Task("q", "which")

    def build(self, evaluate=better, policy="p1", catalog=None, **options):
        return Releases(self.path, catalog or self.catalog, policy=policy, evaluate=evaluate, **options)

    def test_restart_inflight_pinning_and_lock_restore(self):
        row = self.system.propose(self.parent, self.b)
        with self.system.lease() as (pinned, old):
            second = self.build()
            active = second.publish(row["id"], approve=lambda key: key == row["id"])
            self.assertEqual(second.start(self.a), active)
            self.assertEqual(pinned, self.initial)
            self.assertEqual(old.profile.build().run(self.task).answer, "a")
            self.assertEqual(self.system.run(self.task)[1].answer, "b")
        third = self.build()
        rollback = third.state()["history"][-1]["restore"]
        self.assertNotEqual(rollback, row["id"])
        with self.assertRaises(PermissionError):
            third.restore(active["id"], self.parent, approve=lambda key: key == row["id"])
        restored = third.restore(active["id"], self.parent, approve=lambda key: key == rollback)
        self.assertEqual((restored["generation"], restored["lock"]), (3, self.initial["lock"]))
        self.assertNotEqual(restored["id"], self.parent)
        with self.assertRaises(Conflict):
            self.system.publish(row["id"], approve=allow)
        self.assertEqual(self.system.run(self.task)[1].answer, "a")

    def test_checkpoint_uses_original_lock_after_publish(self):
        task = Task("t", "pause")
        record, waiting = self.system.run(task)
        offer = self.system.propose(self.parent, self.b)
        self.system.publish(offer["id"], approve=allow)
        resume = dict(resume=waiting.checkpoint, event={"kind": "resume"})
        with self.assertRaises(ValueError):
            self.system.run(task, **resume)
        manager = self.build()
        self.assertEqual(manager.run(task, release=record["id"], **resume)[1].answer, "a")
        denied = self.build(control=lambda: RunControl(authorize=lambda *_: False))
        with self.assertRaises(PermissionError):
            denied.run(task, release=record["id"], **resume)

    def test_rejected_changes_and_tampered_reports_do_not_activate(self):
        for score in (Comparison("x", 1, 1, 2, 0), Comparison("x", 1, 2, 3, 1)):
            offer = self.build(evaluate=lambda *_: score).propose(self.parent, self.b)
            self.assertFalse(offer["eligible"])
            with self.assertRaises(PermissionError):
                self.system.publish(offer["id"], approve=allow)
        offer["eligible"] = True
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE reviews SET body=? WHERE id=?", (json.dumps(offer), offer["id"]))
        db.close()
        with self.assertRaises(Conflict):
            self.system.publish(offer["id"], approve=allow)
        self.assertEqual(self.system.current(), self.initial)

    def test_policy_or_binding_change_refuses_old_offer(self):
        row = self.system.propose(self.parent, self.b)
        with self.assertRaises(Conflict):
            self.build(policy="p2").publish(row["id"], approve=allow)
        changed = [replace(item, description="new") if item.key == "b" else item for item in self.presets]
        with self.assertRaisesRegex(ValueError, "lock mismatch"):
            self.build(catalog=Catalog(changed, registry=self.reg)).publish(row["id"], approve=allow)
        self.assertEqual(self.system.current(), self.initial)
        with self.assertRaises(PermissionError):
            self.system.publish(row["id"], approve=lambda key: 1)
        with self.assertRaises(PermissionError):
            self.system.trial(self.b, self.task)

    def test_competing_writers_can_only_approve_once(self):
        rows = [self.system.propose(self.parent, doc) for doc in (self.b, self.c)]

        def write(row):
            try:
                self.build().publish(row["id"], approve=allow)
                return "ok"
            except Conflict:
                return "stale"

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(write, rows)), ["ok", "stale"])
        self.assertEqual(self.system.current()["generation"], 2)
        with self.assertRaises(Conflict):
            self.system.propose(self.parent, self.a)

    def test_optimizer_only_sees_registered_choices_and_cannot_publish(self):
        def evaluate(before, after):
            return Comparison("v1", 1, 3 if after.strategy.name == "b" else 2, 3, 0)

        managed = self.build(evaluate=evaluate, candidates=(self.a, self.c, self.b))
        result = managed.optimize(self.parent)
        self.assertEqual(result["tested"], 2)
        self.assertEqual(managed.current(), self.initial)
        reviews = managed.state()["reviews"]
        best, = [item for item in reviews if item["id"] == result["best"]]
        self.assertEqual((best["actor"], best["definition"]), ("optimizer", self.b))
        self.assertNotIn("assembly", json.dumps(reviews))
        with self.assertRaises(PermissionError):
            managed.publish(best["id"], approve=lambda key: False)

    def test_inconsistent_or_failed_evaluations_are_not_saved(self):
        def changed(old, new):
            return Comparison(new.strategy.name, 0, 1, 1, 0)
        with self.assertRaisesRegex(ValueError, "Incomparable"):
            self.build(changed, candidates=(self.b, self.c)).optimize(self.parent)
        with self.assertRaises(TypeError):
            self.build(lambda *_: True).propose(self.parent, self.b)
        self.assertEqual(self.system.state()["reviews"], [])
        for numbers in [(True, 2, 2, 0), (3, 0, 3, 0), (1, 2, 1, 0), (0, 1, 1, 1)]:
            with self.assertRaises(ValueError):
                Comparison("x", *numbers)

    def test_old_resource_only_retires_at_lease_exit(self):
        closed = []

        class Resource(Answer):
            def close(self):
                closed.append(self.name)

        reg = dict(self.reg)
        reg["strategy", "local"] = Factory("strategy", "1", lambda: Resource("local"))
        specs = [replace(p, recipe=dict(p.recipe, strategy="local")) if p.key == "a" else p
                 for p in self.presets]
        other = Releases(self.path.with_name("other.sqlite"), Catalog(specs, registry=reg),
                         policy="v1", evaluate=better)
        parent = other.start(self.a)
        offer = other.propose(parent["id"], self.b)
        closed.clear()
        with other.lease() as (_, old):
            other.publish(offer["id"], approve=allow)
            self.assertEqual(old.profile.build().run(self.task).answer, "local")
            self.assertEqual(closed, [])
        self.assertEqual(closed, ["local"])
