"""Test a trusted third-party assembly repeatedly without a live service."""

from dataclasses import dataclass
from hashlib import sha256
from typing import Callable
from . import assemble


@dataclass(frozen=True)
class Prompt:
    revision: str
    policy: str
    scenario: str

    def apply(self, task):
        """Keep the request and reference data separate from trusted policy text."""
        from dataclasses import replace
        return replace(task, instructions="\n\n".join(
            part for part in (self.policy, self.scenario, task.instructions) if part
        ))

    @property
    def digest(self):
        import json
        return sha256(json.dumps([self.revision, self.policy, self.scenario]).encode()).hexdigest()


def verify(recipe, task, check: Callable, *, registry=None, allowed=None):
    """Run twice with the first lock, validate terminal events, fresh ownership and caller assertions."""
    lock, identifiers = None, []
    for _ in range(2):
        with assemble(recipe, registry=registry, expected=lock, allowed=allowed) as app:
            lock = app.lock
            events = []
            result = app.profile.build(events.append).run(task)
            root = [event for event in events if event.run_id == result.run_id]
            if (not root or root[0].kind != "run_started" or root[-1].kind != "run_finished"
                    or [event.sequence for event in root] != list(range(1, len(root)+1))):
                raise ValueError("Incomplete trace")
            if result.run_id in identifiers or check(result, events) is not True:
                raise ValueError("Plugin contract failed")
            identifiers.append(result.run_id)
    return lock


def check_tool_plugin(plugin, call, accepts, *, released, providers=()):
    """Exercise a trusted read-only plugin with real runs, using only public host APIs.

    'released' checks that the plugin has no outstanding resources. The caller supplies
    synthetic arguments, an isolated backend, and an assertion on each observation.
    """
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from arcloom import Plugin, Profile, ToolAccess
    from arcloom.contracts import Reply, Task
    from arcloom.plugins import resolve_plugins

    class Abort(Exception):
        pass

    def fail(ctx):
        raise Abort()

    sentinel = Plugin("contract-abort", "1", fail)
    plugins = (*providers, plugin)
    subject = resolve_plugins(plugins)
    if subject[-1].requires:
        try:
            resolve_plugins((subject[-1],))
        except ValueError as error:
            if "missing services" not in str(error):
                raise
        else:
            raise AssertionError("Missing dependencies unexpectedly resolved")

    class Exercise:
        name = "contract"

        def __init__(self, gate=None):
            self.gate = gate

        def step(self, run, stage):
            if self.gate:
                self.gate.wait(timeout=5)
            run.call_tool(call)
            return Reply("checked")

    def run(*, deny=False, gate=None, broken=False):
        # Resolve first to ensure the abort fixture is mounted after the subject.
        profile = Profile("contract", strategy=Exercise(gate),
                          plugins=(*subject, sentinel) if broken else subject,
                          access=ToolAccess(deny=(call.name,) if deny else ()))
        result = profile.build().run(Task("demo", "test"))
        observed = result.state.history[-1]
        if deny:
            if result.tool_calls or not observed.failure or observed.failure.code != "tool_forbidden":
                raise AssertionError("Denied tool was not blocked")
        elif result.tool_calls != 1 or accepts(observed) is not True:
            raise AssertionError("Unexpected plugin result")
        return result.run_id

    def clean():
        if released() is not True:
            raise AssertionError("Plugin did not release resources")

    try:
        run(broken=True)
    except Abort:
        clean()
    else:
        raise AssertionError("Failure probe did not abort")
    ids = [run(deny=True), run(), run()]
    clean()
    gate = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(run, gate=gate) for _ in range(2)]
        ids.extend(job.result() for job in jobs)
    clean()
    if len(set(ids)) != 5:
        raise AssertionError("Reused run identity")
    return {"runs": len(ids), "calls": 4, "denied": 1, "aborted": 1}
