"""The server, not client metadata, chooses authoring and release authority."""

from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from arcloom import Profile, RunControl
from arcloom.contracts import Reply
from arcloom_config.catalog import Catalog, Preset
from arcloom_config.releases import Comparison, Releases
from arcloom_config.studio import Studio, Workspace


class Response:
    def __init__(self, name):
        self.name = name

    def step(self, run, stage):
        return Reply(self.name)


class StudioTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        presets = [Preset(n, "1", n, dict(schema=1, revision="1", profile="private-" + n))
                   for n in ("a", "b")]
        registry = {("profile", "private-" + n): Profile(n, strategy=Response(n)) for n in ("a", "b")}
        catalog = Catalog(presets, registry=registry)
        self.b = catalog.select("b", "1")
        self.service = Releases(Path(tmp.name) / "local.db", catalog, policy="orders",
                                evaluate=lambda *_: Comparison("test", 0, 1, 1, 0),
                                candidates=[self.b], trial_control=RunControl)
        self.parent = self.service.start(catalog.select("a", "1"))["id"]

    def work(self, role):
        return Workspace(self.service, role=role, title="Test", example="Start")

    def test_user_only_runs_active_and_cannot_inject_a_role_or_score(self):
        for role in ("user", "builder"):
            workspace = self.work(role)
            with self.assertRaises(PermissionError):
                workspace.handle(dict(action="publish", review="x", approval="x"))
            with self.assertRaises(ValueError):
                workspace.handle(dict(action="run", request="abc", role="publisher"))
        user = self.work("user")
        self.assertEqual(set(user.handle(dict(action="state"))), {"role", "title", "generation", "example"})
        with self.assertRaises(PermissionError):
            user.handle(dict(action="trial", definition=self.b, request="abc"))
        self.assertEqual(user.handle(dict(action="run", request="abc"))["answer"], "a")
        builder = self.work("builder")
        self.assertNotIn("private-", json.dumps(builder.handle(dict(action="state"))))
        with self.assertRaises(ValueError):
            builder.handle(dict(action="propose", parent=self.parent, definition=self.b, score=100))
        with self.assertRaises(ValueError):
            builder.handle(dict(action="import", text='{"apiVersion":1,"apiVersion":2}'))

    def test_trial_independent_review_publish_restore_and_user_refresh(self):
        user, builder, pub = [self.work(s) for s in ("user", "builder", "publisher")]
        doc = builder.handle(dict(action="import", text=json.dumps(self.b)))
        result = builder.handle(dict(action="trial", definition=doc, request="abc"))
        self.assertEqual((result["answer"], result["generation"]), ("b", None))
        response = builder.handle(dict(action="propose", parent=self.parent, definition=doc))
        self.assertTrue(response["eligible"])
        self.assertEqual(user.handle(dict(action="run", request="abc"))["answer"], "a")
        rid = response["review"]
        with self.assertRaises(PermissionError):
            pub.handle(dict(action="publish", review=rid, approval="wrong"))
        self.assertEqual(pub.handle(dict(action="publish", review=rid, approval=rid))["generation"], 2)
        self.assertEqual(user.handle(dict(action="run", request="abc"))["answer"], "b")
        now, old = pub.handle(dict(action="state"))["history"]
        pub.handle(dict(action="restore", parent=now["id"], target=old["id"], approval=old["restore"]))
        self.assertEqual(user.handle(dict(action="run", request="abc"))["answer"], "a")

    def test_loopback_assets_session_key_origin_and_invalid_payload(self):
        with Studio(self.work("builder")) as server:
            thread = Thread(target=server.serve_forever, args=(0.02,))
            thread.start()

            def send(path, data=None, **overrides):
                conn = HTTPConnection(*server.server_address, timeout=5)
                try:
                    headers = {"Content-Type": "application/json", "Origin": server.origin,
                               "X-ArcLoom-Key": server.key.decode(), **overrides}
                    conn.request("GET" if data is None else "POST", path, data, headers)
                    reply = conn.getresponse()
                    body = reply.read()
                    self.assertNotIn(server.key, body)
                    self.assertEqual(reply.getheader("Cache-Control"), "no-store")
                    return reply.status
                finally:
                    conn.close()

            try:
                for path in ("/", "/studio.css", "/studio.js", "/arcloom.png"):
                    self.assertEqual(send(path), 200)
                self.assertEqual(send("/../README.md"), 404)
                state = '{"action":"state"}'
                self.assertEqual(send("/api", state), 200)
                self.assertEqual(send("/api", state, **{"X-ArcLoom-Key": "wrong"}), 403)
                self.assertEqual(send("/api", state, Origin="null"), 403)
                self.assertEqual(send("/api", state, Host="localhost"), 403)
                self.assertEqual(send("/api", '{"action":"run","action":"state"}'), 400)
                self.assertEqual(send("/api", '{"action":"publish"}'), 403)
                self.assertEqual(send("/api", '{"action":"run","request":""}'), 400)
            finally:
                server.shutdown()
                thread.join(timeout=2)
