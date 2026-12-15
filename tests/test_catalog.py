from dataclasses import replace
import json
import unittest

from arcloom import Profile
from arcloom.contracts import Reply, Task
from arcloom.host import Defaults
from arcloom.managed import Managed
from arcloom.ports import Driver, Finish
from arcloom.services import LocalExecutor
from arcloom_config import Factory
from arcloom_config.catalog import Catalog, Choice, Preset, Setting


class Echo:
    name = "echo@1"

    def step(self, run, stage):
        return Reply(run.task.request)


def demo():
    field = Setting("style", "Answer", (
        Choice("plain", "Plain", {}),
        Choice("managed", "Reviewed", {"strategy": "checked"}),
    ))
    return Preset("desk", "1", "Desk", dict(schema=1, revision="base", profile="example"), (field,))


def components():
    driver = Driver("checked", "1", (), (), lambda view: Finish(view.request.upper()))
    managed = Managed(driver, scope="test", policy="strict",
                      deliver=lambda run, view, text: text == view.request.upper())
    return {("profile", "example"): Profile("base", strategy=Echo()), ("strategy", "checked"): managed}


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog([demo()], registry=components())
        self.task = Task("one", "hello")

    def test_same_lock_for_json_and_sdk_without_leaking_selectors(self):
        doc = self.catalog.select("desk", "1", style="managed")
        from_json = self.catalog.loads(json.dumps(doc))
        self.assertEqual(self.catalog.lock(doc), self.catalog.lock(from_json))
        self.assertEqual(self.catalog.run(from_json, self.task).answer, "HELLO")
        self.assertEqual(self.catalog.run(self.catalog.select("desk", "1"), self.task).answer, "hello")
        self.assertNotIn("checked", json.dumps(self.catalog.describe()))

    def test_reject_injection_before_lookup_or_factory(self):
        calls = []
        reg = {("profile", "example"): Factory("profile", "1", lambda: calls.append("opened"))}
        catalog = Catalog([demo()], registry=reg)
        doc = catalog.select("desk", "1")
        for patch in ({"version": "2"}, {"harness": "mod:fn"}, {"apiVersion": 1},
                      {"profile": "other"}, {"choices": {}}, {"choices": {"style": "module:main"}},
                      {"choices": {"style": "plain", "access": []}}, {"choices": {"style": True}}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                catalog.lock(dict(doc, **patch))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            catalog.loads('{"harness":"a","harness":"b"}')
        catalog.preview(doc)
        self.assertEqual(calls, [])

    def test_conflicts_permissions_and_unknown_versions(self):
        base = demo()
        setting = base.settings[0]
        variants = [replace(setting, choices=()), replace(setting, choices=(Choice("go", "go", {"access": {}}),))]
        for bad in [(setting, setting), (setting, replace(setting, key="conflict")), *[(s,) for s in variants]]:
            with self.assertRaises(ValueError):
                Catalog([replace(base, settings=bad)])
        with self.assertRaises(ValueError):
            Catalog([base, base])

    def test_catalog_copy_and_lock_drift(self):
        base = demo()
        catalog = Catalog([base, replace(base, version="2")], registry=components())
        doc = catalog.select("desk", "1")
        lock = catalog.lock(doc)
        base.recipe["profile"] = "other"
        self.assertEqual(lock, catalog.lock(doc))
        with self.assertRaisesRegex(ValueError, "lock mismatch"):
            catalog.run(catalog.select("desk", "2"), self.task, expected=lock)

        class Alternative(LocalExecutor):
            name = "other@1"

        other = Catalog([demo()], registry=components(), defaults=Defaults(executor=Alternative()))
        with self.assertRaisesRegex(ValueError, "lock mismatch"):
            other.run(doc, self.task, expected=lock)

    def test_factories_close_on_late_lock_mismatch_and_failure(self):
        closed = []

        class Resource(LocalExecutor):
            def close(self):
                closed.append("closed")

        reg = dict(components())
        reg["executor", "resource"] = Factory("executor", "1", Resource)
        preset = replace(demo(), recipe=dict(demo().recipe, executor="resource"))
        catalog = Catalog([preset], registry=reg)
        doc = catalog.select("desk", "1")
        lock = catalog.lock(doc)
        with self.assertRaises(ValueError):
            catalog.run(doc, self.task, expected=dict(lock, runtime="wrong"))
        with self.assertRaises(RuntimeError):
            with catalog.open(doc):
                raise RuntimeError("request failed")
        self.assertEqual(closed, ["closed"] * 3)
