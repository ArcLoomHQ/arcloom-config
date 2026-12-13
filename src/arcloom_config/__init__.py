"""Load trusted JSON recipes without evaluating Python expressions or import paths."""

from __future__ import annotations

import json
import re
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from hashlib import sha256
from importlib import metadata
from pathlib import Path
from typing import Callable

from arcloom import Plugin, Profile
from arcloom.contracts import FinishCheck, Tool
from arcloom.discovery import load_entry_point
from arcloom.loops import ToolLoop
from arcloom.services import Extension, LocalExecutor

_SINGLE = {
    "model": "decide", "executor": "invoke", "loop": "run", "strategy": "step",
    "context_builder": "__call__", "state_store": "__call__", "retry_policy": "should_retry",
    "context_policy": "prepare",
}
_MULTI = {"plugins": Plugin, "tools": Tool, "extensions": Extension, "finish_checks": FinishCheck}
_GROUPS = {"profile": "arcloom.profiles", "plugins": "arcloom.plugins", "strategy": "arcloom.strategies"}
_FIELDS = {"schema", "revision", "profile", "requires", "limits", "context", "access", "tree_limits",
           *_SINGLE, *_MULTI}


@dataclass(frozen=True)
class Factory:
    slot: str
    version: str
    create: Callable
    api: int = 1


@dataclass(frozen=True)
class Assembly:
    profile: Profile
    lock: dict


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key: {key}")
        result[key] = value
    return result


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)


def read_lock(path):
    lock = read(path)
    if not isinstance(lock, dict) or lock.get("schema") != 1:
        raise ValueError("Invalid configuration lock")
    return lock


def _validate_json(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or key.lower() in {
                "api_key", "password", "secret", "token", "authorization", "access_token",
            }:
                raise ValueError("Use environment variable names instead of credentials")
            _validate_json(item)
    elif isinstance(value, list):
        for item in value:
            _validate_json(item)


def _validate(raw):
    if not isinstance(raw, dict):
        raise ValueError("Expected a JSON object")
    _validate_json(raw)
    if set(raw) - _FIELDS:
        raise ValueError(f"Unknown configuration fields: {sorted(set(raw) - _FIELDS)}")
    if type(raw.get("schema")) is not int or raw["schema"] != 1:
        raise ValueError("Expected schema 1")
    if not isinstance(raw.get("revision"), str) or not re.fullmatch(r"[\w.-]{1,64}", raw["revision"]):
        raise ValueError("Expected a nonempty revision label")
    if "profile" not in raw:
        raise ValueError("Missing profile")
    for first, second in (("loop", "strategy"), ("context", "context_policy")):
        if first in raw and second in raw:
            raise ValueError(f"Choose either {first} or {second}")
    for key in _MULTI:
        if key in raw and not isinstance(raw[key], list):
            raise ValueError(f"Expected a list for {key}")
    requires = raw.get("requires", {})
    if not isinstance(requires, dict):
        raise ValueError("Expected a package version map")
    for name, version in requires.items():
        if not isinstance(version, str) or metadata.version(name) != version:
            raise ValueError(f"Package version mismatch: {name}")
    for key in ("limits", "tree_limits"):
        limits = raw.get(key, {})
        if not isinstance(limits, dict) or any(type(n) is not int or n < 1 for n in limits.values()):
            raise ValueError(f"Invalid {key}")
    return json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _resolve(slot, selection, registry, stack, versions):
    spec = {"name": selection} if isinstance(selection, str) else selection
    if not isinstance(spec, dict) or set(spec) - {"name", "version", "options", "enabled"}:
        raise ValueError(f"Invalid {slot} selector")
    name, options = spec.get("name"), spec.get("options", {})
    if not isinstance(name, str) or not name.strip() or not isinstance(options, dict):
        raise ValueError(f"Invalid {slot} name or options")
    if type(spec.get("enabled", True)) is not bool:
        raise ValueError("Expected a boolean enabled flag")
    if not spec.get("enabled", True):
        if slot not in _MULTI:
            raise ValueError("Only list components may be disabled")
        return None
    key = (slot, name)
    if key in registry:
        entry = registry[key]
    elif key == ("loop", "tools"):
        entry = Factory("loop", "1", ToolLoop)
    elif key == ("executor", "local"):
        entry = Factory("executor", "1", LocalExecutor)
    else:
        group = _GROUPS.get(slot, "arcloom.components." + slot)
        entry = load_entry_point(group, name)
    if isinstance(entry, Factory):
        if entry.slot != slot or type(entry.api) is not int or entry.api != 1 or not entry.version:
            raise ValueError(f"Invalid factory contract for {slot}/{name}")
        value = entry.create(**options)
        version = entry.version
        close = getattr(value, "close", None)
        if close is not None:
            stack.callback(close)
    elif slot in _GROUPS:
        if options:
            raise ValueError(f"Use a Factory for configurable {slot} components")
        value = entry() if callable(entry) else entry
        version = getattr(value, "version", getattr(value, "name", None))
    else:
        raise ValueError(f"Expected Factory for {slot}")
    if not isinstance(version, str) or not version or spec.get("version", version) != version:
        raise ValueError(f"Component version mismatch: {slot}/{name}")
    if slot == "profile" and not isinstance(value, Profile):
        raise TypeError("Expected a Profile")
    if slot in _MULTI and not isinstance(value, _MULTI[slot]):
        raise TypeError(f"Incorrect component for {slot}")
    if slot in _SINGLE and (not callable(getattr(value, _SINGLE[slot], None)) or
                            not isinstance(getattr(value, "name", None), str)):
        raise TypeError(f"Incorrect component for {slot}")
    versions.append([slot, name, version])
    return value


@contextmanager
def assemble(recipe, *, registry=None, expected=None):
    """Bind a profile for the scope of the with block. Registry instances are caller-owned."""
    canonical = _validate(recipe)
    data = json.loads(canonical)
    versions = []
    with ExitStack() as stack:
        def resolve(slot, spec):
            return _resolve(slot, spec, registry or {}, stack, versions)

        profile = resolve("profile", data["profile"])
        changes = {}
        for slot in _SINGLE:
            if slot in data:
                changes[slot] = resolve(slot, data[slot])
        for slot in _MULTI:
            if slot in data:
                parts = (resolve(slot, spec) for spec in data[slot])
                changes[slot] = tuple(part for part in parts if part is not None)
        if "strategy" in changes:
            changes["loop"] = None
        if "loop" in changes:
            changes["strategy"] = None
        if "limits" in data:
            changes["limits"] = replace(profile.limits, **data["limits"])
        if "access" in data or "tree_limits" in data:
            from arcloom import ToolAccess, TreeLimits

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
        packages = {}
        for dist in metadata.distributions():
            name = dist.metadata.get("Name", "")
            if name.lower().replace("_", "-").startswith("arcloom") or name in data.get("requires", {}):
                packages[name] = dist.version
        lock = {
            "schema": 1, "revision": data["revision"], "config_sha256": sha256(canonical.encode()).hexdigest(),
            "components": versions, "packages": packages,
            "plugins": [[p.name, p.version, p.api_version] for p in host.plugins],
            "tools": [[name, tool.version] for name, tool in host.tools.items()],
        }
        if expected is not None and lock != expected:
            raise ValueError("Configuration lock mismatch")
        identity = sha256(json.dumps(lock, sort_keys=True).encode()).hexdigest()
        yield Assembly(replace(profile, name=f"{profile.name}/{data['revision']}/{identity}"), lock)
