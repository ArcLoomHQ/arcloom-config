import unittest

from arcloom import Profile
from arcloom.contracts import Decision, Reply, Task
from arcloom_config import assemble


class Model:
    name = "answer"

    def decide(self, view):
        return Decision(Reply("ok"))


class BuiltinTests(unittest.TestCase):
    def test_select_access_tree_limits_and_local_executor(self):
        source = dict(schema=1, revision="v1", profile="simple", loop="tools",
                      access={"allow": []}, tree_limits={"steps": 2, "tool_calls": 1},
                      executor="local")
        with assemble(source, registry={("profile", "simple"): Profile("simple", Model())}) as app:
            self.assertEqual(app.profile.access.allow, ())
            result = app.profile.build().run(Task("a", "x"))
            self.assertEqual((result.tree_steps, result.tree_tool_calls), (1, 0))
