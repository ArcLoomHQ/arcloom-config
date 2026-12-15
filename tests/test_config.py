import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from arcloom import Plugin, Profile
from arcloom.contracts import Decision, Reply, Task
from arcloom_config import Factory, assemble, read, read_lock


class Echo:
    name = "echo@1"

    def __init__(self, prefix=""):
        self.prefix = prefix

    def decide(self, context):
        return Decision(Reply(self.prefix + context.task.request))


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.registry = {("profile", "base"): Profile("base", Echo()),
                         ("model", "second"): Factory("model", "2", Echo)}
        self.base = dict(schema=1, revision="r1", profile="base")

    def test_swap_lock_and_rollback(self):
        config = dict(self.base, model={"name": "second", "version": "2", "options": {"prefix": "new:"}},
                      plugins=[{"name": "absent", "enabled": False}], limits={"steps": 3})
        with assemble(config, registry=self.registry) as app:
            self.assertEqual(app.profile.build().run(Task("id", "hi")).answer, "new:hi")
            self.assertNotIn("new:", str(app.lock))
        with self.assertRaisesRegex(ValueError, "lock"):
            with assemble(self.base, registry=self.registry, expected=app.lock):
                pass
        with assemble(config, registry=self.registry, expected=app.lock) as restored:
            self.assertEqual(app.profile.name, restored.profile.name)

    def test_invalid_before_execution(self):
        for field in ({"schema": True}, {"bad": 1}, {"limits": {"steps": False}},
                      {"model": {"name": "second", "version": "3"}},
                      {"profile": {"name": "base", "options": {"api_key": "x"}}},
                      {"strategy": "any", "loop": "tools"}):
            with self.assertRaises((TypeError, ValueError)):
                with assemble(dict(self.base, **field), registry=self.registry):
                    self.fail()

    def test_factory_released_on_dependency_error(self):
        closed = []

        class Managed(Echo):
            def close(self):
                closed.append("model")

        self.registry["model", "managed"] = Factory("model", "1", Managed)
        self.registry["plugins", "consumer"] = Plugin("consumer", "1", lambda ctx: None, requires=("x@1",))
        with self.assertRaises(ValueError):
            with assemble(dict(self.base, model="managed", plugins=["consumer"]), registry=self.registry):
                self.fail()
        self.assertEqual(closed, ["model"])

    def test_duplicate_json_keys_and_wrong_package(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.json"
            path.write_text('{"schema": 1, "schema": 2}', encoding="utf8")
            with self.assertRaises(ValueError):
                read(path)
            path.write_text("null", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "lock"):
                read_lock(path)
        with patch("arcloom_config.metadata.version", return_value="1.0"):
            with self.assertRaisesRegex(ValueError, "Package"):
                with assemble(dict(self.base, requires={"addon": "2.0"}), registry=self.registry):
                    pass

    def test_explicit_strategy_replaces_loop_without_clearing_itself(self):
        from arcloom.loops import ToolLoop

        class Direct:
            name = "direct"

            def step(self, run, stage):
                return Reply("selected")

        registry = {("profile", "base"): Profile("base", Echo(), loop=ToolLoop()),
                    ("strategy", "direct"): Direct()}
        with assemble(dict(self.base, strategy="direct"), registry=registry) as app:
            self.assertIsNone(app.profile.loop)
            result = app.profile.build().run(Task("t", "question"))
            self.assertEqual((result.answer, result.steps, result.strategy_steps), ("selected", 0, 1))
