from unittest import TestCase
from arcloom import Profile
from arcloom_config import Factory
from arcloom_config.rollout import Rollout


class RolloutTests(TestCase):
    def test_pinned_lease_reject_and_rollback(self):
        closed = []
        class Managed:
            name = "managed"
            def decide(self, ctx):
                raise AssertionError("No model needed")
            def close(self):
                closed.append(self.name)
        registry = {("profile", "base"):Profile("base", Managed()),
                    ("model", "managed"):Factory("model","1",Managed)}
        v1 = dict(schema=1,revision="v1",profile="base",model="managed")
        v2 = dict(v1,revision="v2")
        service = Rollout()
        lock = service.install(v1, registry=registry)
        with service.lease() as first:
            with self.assertRaises(ValueError):
                service.install(v2, registry=registry, check=lambda app: False)
            service.install(v2, registry=registry)
            self.assertEqual(len(closed), 1)
            with service.lease() as second:
                self.assertNotEqual(first.profile.name, second.profile.name)
            self.assertEqual(first.lock,lock)
        self.assertEqual(len(closed),2)
        service.install(v1, registry=registry, expected=lock)
        with service.lease() as reverted:
            self.assertEqual(reverted.lock,lock)
            self.assertFalse(service.close(timeout=0))
        self.assertTrue(service.close(timeout=0.2))
        self.assertEqual(len(closed),4)
        with self.assertRaises(RuntimeError):
            with service.lease():
                self.fail()
