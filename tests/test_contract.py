import unittest
from arcloom import Profile
from arcloom.contracts import Reply, Task
from arcloom_config.contracts import verify, Prompt


class Work:
    name = "demo"

    def step(self, run, stage):
        return Reply(run.task.request)


class Contract(unittest.TestCase):
    def test_layer_changes_and_verified_reassembly(self):
        task = Task("demo","hello")
        prompt = Prompt("v1","trusted","task")
        self.assertNotEqual(prompt.digest, Prompt("v1","task","trusted").digest)
        self.assertEqual(prompt.apply(task).request, task.request)
        registry = {("profile","demo"):Profile("test",strategy=Work())}
        recipe = {"schema":1, "revision":"test", "profile":"demo"}
        self.assertIn("selectors", verify(recipe, task, lambda r, e: r.answer=="hello", registry=registry))
        with self.assertRaises(ValueError):
            verify(recipe, task, lambda r, e: False, registry=registry)
