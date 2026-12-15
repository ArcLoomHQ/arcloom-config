"""Preflight checks precede factory calls. Completion verifies actual component identity."""

from hashlib import sha256
from importlib import metadata
import json

from ..shared.factories import BUILTINS, check_factory
from ..assembly.types import Factory
from ..recipes.loader import input_digests
from ..recipes.validation import iter_selections, validate_recipe
from ..shared.json_io import read
from ..shared.slots import entry_group, selection


def read_lock(path):
    """Read an existing schema-1 lock without activating it."""
    lock = read(path)
    if not isinstance(lock, dict) or type(lock.get("schema")) is not int or lock["schema"] != 1:
        raise ValueError("Invalid configuration lock")
    return lock


def preview(recipe, *, registry=None, allowed=None, approved=None):
    """Check selectors, inputs and installed packages without importing plugins."""
    canonical = validate_recipe(recipe)
    return inspect_plan(recipe, canonical, registry=registry, allowed=allowed, approved=approved)


def inspect_plan(recipe, canonical, *, registry, allowed, approved):
    selectors = []
    for slot, entry in iter_selections(recipe):
        spec = selection(slot, entry)
        if spec is None:
            continue
        name = spec["name"]
        group = entry_group(slot)
        key = (slot, name)
        if key in (registry or {}) or key in BUILTINS:
            group = "local"
            component = (registry or {}).get(key, BUILTINS.get(key))
            if isinstance(component, Factory):
                check_factory(component, slot, spec)
        selectors.append([group, name])
    from ..inventory import inventory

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
            "inputs": input_digests(recipe), "evidence": evidence,
            "selectors": selectors, "packages": packages, "artifacts": artifacts, "owners": owners}


def check_lock(expected, actual, *, complete=False):
    if expected is None:
        return
    if not isinstance(expected, dict) or any(expected.get(k) != v for k, v in actual.items()):
        raise ValueError("Configuration lock mismatch")
    if complete and actual != expected:
        raise ValueError("Configuration lock mismatch")


def lock_identity(lock):
    # Preserve schema 1's original spaces and ASCII escaping for checkpoint compatibility.
    return sha256(json.dumps(lock, sort_keys=True).encode()).hexdigest()
