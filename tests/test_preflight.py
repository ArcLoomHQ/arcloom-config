import unittest
from arcloom_config import assemble, Factory, overlay, preview


class Preflight(unittest.TestCase):
    def test_bad_lock_or_late_component_before_resource(self):
        calls = []
        registry = {("profile", "demo"): Factory("profile", "1", lambda: calls.append(1))}
        base = dict(schema=1, revision="v1", profile="demo")
        for data, lock in ((base, {"schema": 1}), (dict(base, cache="unknown"), None),
                           (dict(base, limits={"foo": 1}), None), (dict(base, plugins=[{}]), None),
                           (dict(base, context={"limit": 1}), None),
                           (dict(base, profile=dict(name="demo", version="3")), None)):
            with self.assertRaises(ValueError):
                with assemble(data, registry=registry, expected=lock):
                    self.fail()
        self.assertEqual(calls, [])

    def test_overlay_does_not_reuse_options_or_expose_contents(self):
        base = dict(schema=1, revision="a", profile="p", limits={"steps": 1},
                    model={"name": "a", "options": {"text": "private"}})
        out = overlay(base, {"model": "b", "limits": {"tool_actions": 3}})
        self.assertEqual(out["model"], "b")
        self.assertEqual(out["limits"]["steps"], 1)
        self.assertNotIn("private", str(preview(base, registry={("profile","p"): 1, ("model","a"): 1})))
        with self.assertRaises(PermissionError):
            preview(out, allowed=[])
