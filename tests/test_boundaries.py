"""Compatibility checks for breaking up the original configuration module."""

from hashlib import sha256
import json
import unittest
from unittest.mock import patch

from arcloom import Profile
from arcloom.contracts import Reply, Task
import arcloom_config as config


class Direct:
    name = "direct"

    def step(self, run, stage):
        return Reply(run.task.request)


class Boundaries(unittest.TestCase):
    def setUp(self):
        self.recipe = {"schema": 1, "revision": "first", "profile": "desk",
                       "plugins": [{"enabled": False, "name": "never-import"}]}
        self.profile = Profile("desk", strategy=Direct())
        self.registry = {("profile", "desk"): self.profile}

    def test_schema_one_preserves_both_encodings_and_component_order(self):
        with config.assemble(self.recipe, registry=self.registry) as app:
            canonical = json.dumps(self.recipe, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            self.assertEqual(app.lock["config_sha256"], sha256(canonical.encode()).hexdigest())
            self.assertEqual(app.lock["components"], [["profile", "desk", "desk"]])
            self.assertEqual(app.lock["selectors"], [["local", "desk"]])
            identity = sha256(json.dumps(app.lock, sort_keys=True).encode()).hexdigest()
            self.assertEqual(app.profile.name, "desk/first/" + identity)
        with config.assemble(self.recipe, expected=app.lock, registry=self.registry) as again:
            self.assertIsInstance(again, config.Assembly)
            self.assertEqual(again.profile.build().run(Task("q", "hello")).answer, "hello")

    def test_preview_and_invalid_late_selection_do_not_execute(self):
        with patch("arcloom_config.load_entry_point", return_value=self.profile) as loader:
            config.preview(self.recipe)
            with self.assertRaises(ValueError), config.assemble(dict(self.recipe, extensions=[{"name": ""}])):
                self.fail()
            loader.assert_not_called()
            with config.assemble(self.recipe):
                loader.assert_called_once_with("arcloom.profiles", "desk")

    def test_cleanup_is_reverse_acquisition_even_on_bad_final_lock(self):
        closed = []

        class Storage:
            name = "memory-v2"

            def __call__(self, *args):
                raise AssertionError("must not run")

            def close(self):
                closed.append("storage")

        class Executor:
            name = "remote"

            def invoke(self, *args):
                raise AssertionError("must not run")

            def close(self):
                closed.append("executor")

        self.registry["executor", "remote"] = config.Factory("executor", "1", Executor)
        self.registry["state_store", "memory"] = config.Factory("state_store", "1", Storage)
        recipe = dict(self.recipe, executor="remote", state_store="memory")
        partial = config.preview(recipe, registry=self.registry)
        with self.assertRaisesRegex(ValueError, "lock"):
            with config.assemble(recipe, registry=self.registry, expected=partial):
                self.fail()
        self.assertEqual(closed, ["storage", "executor"])

    def test_selection_errors_stop_before_earlier_factories(self):
        touched = []
        self.registry["profile", "desk"] = config.Factory("profile", "1", lambda: touched.append(True))
        self.registry["executor", "wrong"] = config.Factory("executor", "1", object, api=True)
        for spec in ({"name": "local", "version": "99"}, "wrong", {"name": "other", "enabled": 1}):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                with config.assemble(dict(self.recipe, executor=spec), registry=self.registry):
                    self.fail()
        self.assertFalse(touched)

    def test_public_json_helpers_preserve_unicode_and_reject_ambiguous_inputs(self):
        self.assertEqual(config.canonical_json({"b": 1, "a": "茶"}), '{"a":"茶","b":1}')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            config.parse_json('{"a":{"field": 1,"field":2}}')
        with self.assertRaises(ValueError):
            config.canonical_json({"number": float("nan")})
