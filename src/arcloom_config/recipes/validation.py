"""Check the shape and compatibility of a schema-1 recipe without opening factories."""

from importlib import metadata
import re

from arcloom import ToolAccess, TreeLimits
from arcloom.contracts import Limits

from ..shared.json_io import canonical_json
from ..shared.slots import MULTI_SLOTS, RECIPE_FIELDS, SINGLE_SLOTS


def check_keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or key.lower() in {
                "api_key", "password", "secret", "token", "authorization", "access_token",
            }:
                raise ValueError("Use environment variable names instead of credentials")
            check_keys(item)
    elif isinstance(value, list):
        for item in value:
            check_keys(item)


def validate_recipe(raw):
    """Validate a recipe and return its canonical JSON representation."""
    if not isinstance(raw, dict):
        raise ValueError("Expected a JSON object")
    check_keys(raw)
    if set(raw) - RECIPE_FIELDS:
        raise ValueError(f"Unknown configuration fields: {sorted(set(raw) - RECIPE_FIELDS)}")
    if type(raw.get("schema")) is not int or raw["schema"] != 1:
        raise ValueError("Expected schema 1")
    if not isinstance(raw.get("revision"), str) or not re.fullmatch(r"[\w.-]{1,64}", raw["revision"]):
        raise ValueError("Expected a nonempty revision label")
    if "profile" not in raw:
        raise ValueError("Missing profile")
    for first, second in (("loop", "strategy"), ("context", "context_policy")):
        if first in raw and second in raw:
            raise ValueError(f"Choose either {first} or {second}")
    for key in MULTI_SLOTS:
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
    return canonical_json(raw)


def iter_selections(data):
    for slot in ("profile", *SINGLE_SLOTS, *MULTI_SLOTS):
        if slot not in data:
            continue
        for value in (data[slot] if slot in MULTI_SLOTS else [data[slot]]):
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
