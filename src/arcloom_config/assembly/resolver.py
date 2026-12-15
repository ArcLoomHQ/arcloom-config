"""Resolve a validated selector only after the host approves its source."""

from arcloom import Profile

from ..shared.factories import BUILTINS, check_factory
from ..shared.slots import ENTRY_GROUPS, MULTI_SLOTS, SINGLE_SLOTS, entry_group, selection
from .types import Factory


def resolve_component(slot, entry_spec, registry, stack, versions, load):
    spec = selection(slot, entry_spec)
    if spec is None:
        return None
    name, options = spec["name"], spec.get("options", {})
    key = (slot, name)
    if key in registry:
        entry = registry[key]
    elif key in BUILTINS:
        entry = BUILTINS[key]
    else:
        entry = load(entry_group(slot), name)
    if isinstance(entry, Factory):
        check_factory(entry, slot, spec)
        value = entry.create(**options)
        version = entry.version
        close = getattr(value, "close", None)
        if close is not None:
            stack.callback(close)
    elif slot in ENTRY_GROUPS:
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
    if slot in MULTI_SLOTS and not isinstance(value, MULTI_SLOTS[slot]):
        raise TypeError(f"Incorrect component for {slot}")
    if slot in SINGLE_SLOTS and (not callable(getattr(value, SINGLE_SLOTS[slot], None)) or
                            not isinstance(getattr(value, "name", None), str)):
        raise TypeError(f"Incorrect component for {slot}")
    versions.append([slot, name, version])
    return value
