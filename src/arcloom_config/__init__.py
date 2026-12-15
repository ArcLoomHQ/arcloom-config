"""Public schema-1 configuration API. Optional components load only when selected."""

from importlib import metadata  # Preserve the version lookup seam used by existing callers.

from arcloom.discovery import load_entry_point

from .assembly.builder import bind_profile
from .assembly.types import Assembly, Factory
from .locking.checks import preview, read_lock
from .recipes.loader import overlay, read_recipe
from .recipes.validation import validate_recipe
from .shared.json_io import canonical_json, json_digest, parse_json, read
from .shared.slots import COMPONENT_SLOTS

__all__ = [
    "Assembly", "Factory", "assemble", "preview", "read", "read_recipe", "read_lock", "overlay",
    "validate_recipe", "COMPONENT_SLOTS", "canonical_json", "json_digest", "parse_json",
]


def assemble(recipe, *, registry=None, expected=None, allowed=None, approved=None):
    """Open a checked Assembly in a with block. Factory resources close on exit or failure."""
    return bind_profile(recipe, registry=registry, expected=expected, allowed=allowed,
                        approved=approved, load=load_entry_point)
