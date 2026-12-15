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

from arcloom import Plugin, Profile, ToolAccess, TreeLimits
from arcloom.contracts import FinishCheck, Limits, Tool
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
_FIELDS = {"inputs", "schema", "revision", "profile", "requires", "limits", "context", "access", "tree_limits",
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


class _Recipe(dict):
    """Keep the trusted filesystem root out of the portable configuration digest."""


def _within(root, relative):
    if not isinstance(relative, str) or not relative or Path(relative).anchor:
        raise ValueError("Expected a relative file name")
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Missing file or path outside recipe directory")
    return path


def read_recipe(path, *overrides):
    """Read a bounded single-parent hierarchy. Input files are relative to the entry directory."""
    path = Path(path).resolve(strict=True)
    root, seen, layers = path.parent, set(), []
    while True:
        if path in seen or len(seen) >= 32:
            raise ValueError("Recipe cycle or more than 32 layers")
        seen.add(path)
        layer = read(path)
        if not isinstance(layer, dict):
            raise ValueError("Expected a recipe object")
        layers.append(layer)
        if "extends" not in layer:
            break
        parent = layer.pop("extends")
        if not isinstance(parent, str) or not parent or Path(parent).anchor:
            raise ValueError("Expected a relative parent")
        path = _within(root, str(path.parent.relative_to(root) / parent))
    recipe = _Recipe(overlay(*reversed(layers), *overrides))
    recipe.directory = root
    return recipe


def _inputs(recipe):
    paths = recipe.get("inputs", {})
    if not isinstance(paths, dict) or (paths and not isinstance(recipe, _Recipe)):
        raise ValueError("Use read_recipe for external inputs")
    result = {}
    for label, relative in paths.items():
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", label):
            raise ValueError("Invalid input label")
        digest = sha256()
        with _within(recipe.directory, relative).open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        result[label] = digest.hexdigest()
    return result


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
    try:
        Limits(**raw.get("limits", {}))
        TreeLimits(**raw.get("tree_limits", {}))
        ToolAccess(**raw.get("access", {}))
    except TypeError as error:
        raise ValueError(str(error)) from error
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
        if spec.get("version", entry.version) != entry.version:
            raise ValueError(f"Component version mismatch: {slot}/{name}")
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


def overlay(*layers):
    """Merge maps left to right. A selector or a list is replaced as a unit."""
    merged = {}
    for layer in layers:
        if not isinstance(layer, dict):
            raise TypeError("Expected a configuration layer")
        for key, value in layer.items():
            if key in ("limits", "tree_limits", "context", "requires", "inputs") and isinstance(value, dict):
                value = {**merged.get(key, {}), **value}
            merged[key] = value
    return json.loads(_validate(merged))


def _choices(data):
    for slot in ("profile", *_SINGLE, *_MULTI):
        if slot not in data:
            continue
        for value in (data[slot] if slot in _MULTI else [data[slot]]):
            yield slot, value
    if "context" in data:
        config = data["context"]
        if not isinstance(config, dict):
            raise ValueError("Expected context mapping")
        limit, reserve = config.get("limit"), config.get("reserve_output")
        if type(limit) is not int or type(reserve) is not int or not 0 < reserve < limit:
            raise ValueError("Invalid context reservation")
        for field, value in config.items():
            if field in ("version", "limit", "reserve_output", "explain"):
                continue
            if field not in ("providers", "filters", "ranker", "retriever", "counter", "cache",
                             "offloader", "compressor", "allocator", "assembler", "inspector"):
                raise ValueError(f"Unknown context field {field}")
            multiple = field in ("providers", "filters")
            if multiple and not isinstance(value, list):
                raise ValueError(f"Expected array for {field}")
            for spec in value if multiple else [value]:
                yield "context." + (field[:-1] if multiple else field), spec


def preview(recipe, *, registry=None, allowed=None, approved=None):
    """Inspect declaration and installed metadata without importing selected plugins."""
    canonical = _validate(recipe)
    selectors = []
    for slot, entry in _choices(recipe):
        spec = {"name": entry} if isinstance(entry, str) else entry
        valid = {"name", "options"} if slot.startswith("context.") else {"name", "options", "version", "enabled"}
        if (not isinstance(spec, dict) or set(spec) - valid or not isinstance(spec.get("name"), str)
                or not spec["name"].strip() or not isinstance(spec.get("options", {}), dict)
                or type(spec.get("enabled", True)) is not bool):
            raise ValueError(f"Invalid {slot} selector")
        if not spec.get("enabled", True):
            if slot not in _MULTI:
                raise ValueError("Only list components may be disabled")
            continue
        name = spec["name"]
        group = "arcloom." + slot if slot.startswith("context.") else _GROUPS.get(slot, "arcloom.components." + slot)
        key = (slot, name)
        if key in (registry or {}) or key in (("executor", "local"), ("loop", "tools")):
            group = "local"
            component = (registry or {}).get(key)
            if isinstance(component, Factory) and (component.slot != slot or component.api != 1
                    or spec.get("version", component.version) != component.version):
                raise ValueError(f"Component version mismatch: {slot}/{name}")
        selectors.append([group, name])
    from .inventory import inventory

    if approved is not None:
        if not isinstance(approved, dict):
            raise TypeError("Expected an approval map")
        if allowed is None:
            allowed = tuple(approved)
    packages, artifacts, owners = inventory(selectors, recipe, allowed)
    licenses = {key: metadata.distribution(key).metadata.get("License-Expression") for key in artifacts}
    evidence = {key: {"version": packages[key], "digest": digest, "license": licenses[key]}
                for key, digest in artifacts.items()}
    if approved is not None:
        if any(pkg not in evidence for pkg in owners.values()) or any(
                not record["license"] or approved.get(pkg) != record for pkg, record in evidence.items()):
            raise PermissionError("Component digest, license or version is not approved")
    return {"schema": 1, "revision": recipe["revision"], "config_sha256": sha256(canonical.encode()).hexdigest(),
            "inputs": _inputs(recipe), "evidence": evidence,
            "selectors": selectors, "packages": packages, "artifacts": artifacts, "owners": owners}


@contextmanager
def assemble(recipe, *, registry=None, expected=None, allowed=None, approved=None):
    """Bind a profile for the scope of the with block. Registry instances are caller-owned."""
    data = json.loads(_validate(recipe))
    digest = sha256(_validate(data).encode()).hexdigest()
    if expected is not None and (not isinstance(expected, dict) or expected.get("config_sha256") != digest):
        raise ValueError("Configuration lock mismatch")
    plan = preview(recipe, registry=registry, allowed=allowed, approved=approved)
    if expected is not None and any(expected.get(k) != v for k, v in plan.items()):
        raise ValueError("Configuration lock mismatch")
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
        elif "loop" in changes:
            changes["strategy"] = None
        if "limits" in data:
            changes["limits"] = replace(profile.limits, **data["limits"])
        if "access" in data or "tree_limits" in data:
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
        if expected is not None and lock != expected:
            raise ValueError("Configuration lock mismatch")
        identity = sha256(json.dumps(lock, sort_keys=True).encode()).hexdigest()
        yield Assembly(replace(profile, name=f"{profile.name}/{data['revision']}/{identity}"), lock)
