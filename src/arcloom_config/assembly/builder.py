"""Create one owned profile, including optional context providers and their resources."""

from contextlib import ExitStack, contextmanager
from dataclasses import replace
from hashlib import sha256
import json

from arcloom import ToolAccess, TreeLimits

from ..locking.checks import check_lock, inspect_plan, lock_identity
from ..recipes.validation import validate_recipe
from ..shared.slots import MULTI_SLOTS, SINGLE_SLOTS
from .resolver import resolve_component
from .types import Assembly


@contextmanager
def bind_profile(recipe, *, registry, expected, allowed, approved, load):
    canonical = validate_recipe(recipe)
    data = json.loads(canonical)
    check_lock(expected, {"config_sha256": sha256(canonical.encode()).hexdigest()})
    plan = inspect_plan(recipe, canonical, registry=registry, allowed=allowed, approved=approved)
    check_lock(expected, plan)
    versions = []
    with ExitStack() as stack:
        def resolve(slot, spec):
            return resolve_component(slot, spec, registry or {}, stack, versions, load)

        profile = resolve("profile", data["profile"])
        changes = {}
        for slot in SINGLE_SLOTS:
            if slot in data:
                changes[slot] = resolve(slot, data[slot])
        for slot in MULTI_SLOTS:
            if slot in data:
                parts = (resolve(slot, spec) for spec in data[slot])
                changes[slot] = tuple(part for part in parts if part is not None)
        if "strategy" in changes:
            changes["loop"] = None
        elif "loop" in changes:
            changes["strategy"] = None
        if "limits" in data:
            changes["limits"] = replace(profile.limits, **data["limits"])
        if "access" in data:
            changes["access"] = ToolAccess(**data["access"])
        if "tree_limits" in data:
            changes["tree_limits"] = TreeLimits(**data["tree_limits"])
        if "context" in data:
            from arcloom_context import ContextPipeline

            policy = stack.enter_context(ContextPipeline.from_config(data["context"]))
            versions.append(["context", "pipeline", policy.name])
            changes["context_policy"] = policy
            reader = getattr(policy.offloader, "reader", None)
            if reader is not None:
                changes["plugins"] = (*changes.get("plugins", profile.plugins), reader())
        profile = replace(profile, **changes)
        host = profile.build()
        lock = {
            **plan, "components": versions,
            "plugins": [[p.name, p.version, p.api_version] for p in host.plugins],
            "tools": [[name, tool.version] for name, tool in host.tools.items()],
        }
        check_lock(expected, lock, complete=True)
        identity = lock_identity(lock)
        yield Assembly(replace(profile, name=f"{profile.name}/{data['revision']}/{identity}"), lock)
