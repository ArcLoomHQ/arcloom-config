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
