"""Component slot metadata shared by validation, preview and binding."""

from arcloom import Plugin
from arcloom.contracts import FinishCheck, Tool
from arcloom.services import Extension


SINGLE_SLOTS = {
    "model": "decide", "executor": "invoke", "loop": "run", "strategy": "step",
    "context_builder": "__call__", "state_store": "__call__", "retry_policy": "should_retry",
    "context_policy": "prepare",
}
MULTI_SLOTS = {"plugins": Plugin, "tools": Tool, "extensions": Extension, "finish_checks": FinishCheck}
ENTRY_GROUPS = {"profile": "arcloom.profiles", "plugins": "arcloom.plugins", "strategy": "arcloom.strategies"}
RECIPE_FIELDS = {"inputs", "schema", "revision", "profile", "requires", "limits", "context", "access", "tree_limits",
           *SINGLE_SLOTS, *MULTI_SLOTS}

COMPONENT_SLOTS = frozenset((*SINGLE_SLOTS, *MULTI_SLOTS, "context"))


def entry_group(slot):
    if slot.startswith("context."):
        return "arcloom." + slot
    return ENTRY_GROUPS.get(slot, "arcloom.components." + slot)


def selection(slot, entry):
    """Use the same shape checks for metadata preview and actual assembly."""
    spec = {"name": entry} if isinstance(entry, str) else entry
    valid = {"name", "options"} if slot.startswith("context.") else {"name", "options", "version", "enabled"}
    if (not isinstance(spec, dict) or set(spec) - valid or not isinstance(spec.get("name"), str)
            or not spec["name"].strip() or not isinstance(spec.get("options", {}), dict)
            or type(spec.get("enabled", True)) is not bool):
        raise ValueError(f"Invalid {slot} selector")
    if not spec.get("enabled", True):
        if slot not in MULTI_SLOTS:
            raise ValueError("Only list components may be disabled")
        return None
    return spec
