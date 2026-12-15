"""Load trusted files relative to the entry directory and merge recipe layers."""

from hashlib import sha256
import json
from pathlib import Path
import re

from ..shared.json_io import read
from .validation import validate_recipe


class FileRecipe(dict):
    """Keep the trusted filesystem root out of the portable configuration digest."""


def resolve_input(root, relative):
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
        path = resolve_input(root, str(path.parent.relative_to(root) / parent))
    recipe = FileRecipe(overlay(*reversed(layers), *overrides))
    recipe.directory = root
    return recipe


def input_digests(recipe):
    paths = recipe.get("inputs", {})
    if not isinstance(paths, dict) or (paths and not isinstance(recipe, FileRecipe)):
        raise ValueError("Use read_recipe for external inputs")
    result = {}
    for label, relative in paths.items():
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", label):
            raise ValueError("Invalid input label")
        digest = sha256()
        with resolve_input(recipe.directory, relative).open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        result[label] = digest.hexdigest()
    return result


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
    return json.loads(validate_recipe(merged))
