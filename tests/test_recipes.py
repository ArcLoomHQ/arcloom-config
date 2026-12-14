import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from arcloom import Profile
from arcloom_config import Factory, assemble, preview, read_recipe


class Recipes(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.entry = self.root / "case.json"
        self.entry.write_text(json.dumps({"extends": "base.json", "limits": {"steps": 3}}))
        self.base = self.root / "base.json"
        self.base.write_text(json.dumps(dict(schema=1, revision="r", profile="local",
                                             inputs={"prompt": "a.md"}, limits={"steps": 2, "tool_actions": 4})))
        self.calls = []
        self.reg = {("profile", "local"): Factory("profile", "1", self.create)}

    def create(self):
        self.calls.append(1)
        return Profile("demo", object())

    def test_order_and_recheck_after_read(self):
        prompt = self.root / "a.md"
        prompt.write_text("synthetic test")
        recipe = read_recipe(self.entry, {"limits": {"steps": 1}})
        self.assertEqual(recipe["limits"], dict(tool_actions=4, steps=1))
        expected = preview(recipe, registry=self.reg)
        self.assertNotIn("synthetic", str(expected))
        prompt.write_text("changed")
        with self.assertRaisesRegex(ValueError, "lock"):
            with assemble(recipe, registry=self.reg, expected=expected):
                self.fail()
        self.assertEqual(self.calls, [])

    def test_cycles_absolute_paths_and_duplicate_keys(self):
        for value in ("case.json", str(self.entry.resolve()), "../parent.json"):
            self.base.write_text(json.dumps({"extends": value}))
            with self.assertRaises(ValueError):
                read_recipe(self.entry)
        self.entry.write_text('{"extends":"a","extends":"b"}')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            read_recipe(self.entry)

    def test_license_or_digest_mismatch_before_factory(self):
        recipe = dict(schema=1, revision="r", profile="local")
        with patch("arcloom_config.inventory.inventory", return_value=(
                {"vendor": "1"}, {"vendor": "new"}, {"profile/local": "vendor"})), patch(
                "arcloom_config.metadata.distribution") as dist:
            dist.return_value.metadata = {"License-Expression": "Apache-2.0"}
            allowed = preview(recipe, registry=self.reg)["evidence"]
            for key in ("version", "digest", "license"):
                changed = {"vendor": {**allowed["vendor"], key: "different"}}
                with self.assertRaises(PermissionError):
                    with assemble(recipe, registry=self.reg, approved=changed):
                        self.fail()
        self.assertEqual(self.calls, [])
