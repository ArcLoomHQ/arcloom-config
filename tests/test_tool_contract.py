import unittest

from arcloom import Plugin
from arcloom.contracts import Tool, ToolCall, ToolSpec
from arcloom_config.contracts import check_tool_plugin


class ToolContract(unittest.TestCase):
    def test_failure_cleanup_repetition_permissions_and_overlap(self):
        active, calls = [], []

        def mount(ctx):
            key = object()
            active.append(key)
            ctx.on_close(lambda: active.remove(key))
            source = ctx.require("read@1")

            def execute(args, invocation):
                calls.append(invocation.run_id)
                return {"value": source}

            ctx.add_tool(Tool(ToolSpec("lookup", "", ()), "1", execute, effect="read"))

        plugin = Plugin("read", "1", mount, requires=("read@1",))
        service = Plugin("data", "1", lambda ctx: ctx.provide("read@1", "ok"), provides=("read@1",))
        report = check_tool_plugin(plugin, ToolCall("lookup", {}), lambda obs: obs.result == {"value": "ok"},
                                   released=lambda: not active, providers=(service,))
        self.assertEqual(report, dict(runs=5, calls=4, denied=1, aborted=1))
        self.assertFalse(active)
        self.assertEqual(len(set(calls)), 4)
