"""Allowlisted harness definitions over existing schema-1 recipes."""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
import re
from typing import Optional

from arcloom.host import Defaults

from . import Assembly, _MULTI, _SINGLE, _unique, _validate, assemble, overlay, preview


API = "arcloom/harness-v1"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value):
    return sha256(canonical(value).encode("utf-8")).hexdigest()


def _key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", value):
        raise ValueError("Invalid catalog identifier")
    return value


def _index(items, kind):
    result = {}
    for item in items:
        if (not isinstance(item, kind) or _key(item.key) in result
                or not isinstance(item.label, str) or not item.label.strip()):
            raise ValueError("Expected unique named options")
        result[item.key] = item
    return result


@dataclass(frozen=True)
class Choice:
    """A public identifier and label paired with a host-only recipe overlay."""

    key: str
    label: str
    patch: dict


@dataclass(frozen=True)
class Setting:
    """Exactly one of these choices. The first choice is the default."""

    key: str
    label: str
    choices: tuple[Choice, ...]


@dataclass(frozen=True)
class Preset:
    """A versioned harness. Bump version for changes in application-owned code."""

    key: str
    version: str
    label: str
    recipe: dict
    settings: tuple[Setting, ...] = ()
    description: str = ""


class Catalog:
    """Application-owned presets. Never import a path or factory from a submission."""

    def __init__(self, presets, *, registry=None, defaults: Optional[Defaults] = None,
                 allowed=None, approved=None):
        self._registry = dict(registry or {})
        self._defaults = defaults if defaults is not None else Defaults()
        self._allowed = None if allowed is None else tuple(allowed)
        self._approved = deepcopy(approved)
        self._presets = {}
        for source in presets:
            preset = deepcopy(source)
            if not isinstance(preset, Preset):
                raise TypeError("Expected a Preset")
            pair = _key(preset.key), _key(preset.version)
            if (pair in self._presets or not isinstance(preset.label, str) or not preset.label.strip()
                    or not isinstance(preset.description, str)):
                raise ValueError("Expected a unique named preset version")
            _validate(preset.recipe)
            if preset.recipe.get("inputs"):
                raise ValueError("Bind file-backed assets in a trusted application factory")
            settings = _index(preset.settings, Setting)
            claimed = set()
            for setting in settings.values():
                choices = _index(setting.choices, Choice)
                if not choices:
                    raise ValueError("A setting needs choices")
                owned = set()
                for choice in choices.values():
                    patch = choice.patch
                    if not isinstance(patch, dict) or set(patch) - {*_SINGLE, *_MULTI, "context"}:
                        raise ValueError("A choice must select components only")
                    overlay(preset.recipe, patch)
                    owned.update(patch)
                # Two independent controls must not fight over the same runtime slot.
                for group in ({"loop", "strategy"}, {"context", "context_policy"}):
                    if owned & group:
                        owned.update(group)
                if claimed & owned:
                    raise ValueError("Overlapping settings")
                claimed.update(owned)
            self._presets[pair] = preset
        if not self._presets:
            raise ValueError("An empty catalog cannot run")

    def describe(self):
        """Return display metadata only, without loaders, raw recipes or test data."""
        return [dict(harness=p.key, version=p.version, label=p.label, description=p.description,
                     settings=[dict(key=s.key, label=s.label,
                                    choices=[dict(key=c.key, label=c.label) for c in s.choices])
                               for s in p.settings]) for p in self._presets.values()]

    def select(self, harness, version, **choices):
        """Create the same complete JSON definition accepted by the Studio and the SDK."""
        preset = self._lookup(harness, version)
        values = {s.key: s.choices[0].key for s in preset.settings}
        values.update(choices)
        document = dict(apiVersion=API, harness=harness, version=version, choices=values)
        self._compile(document)
        return document

    def _lookup(self, key, version):
        try:
            return self._presets[_key(key), _key(version)]
        except KeyError as error:
            raise ValueError("Unregistered harness or version") from error

    def _compile(self, document):
        if (type(document) is not dict or set(document) != {"apiVersion", "harness", "version", "choices"}
                or document["apiVersion"] != API or type(document["choices"]) is not dict):
            raise ValueError("Invalid harness definition")
        preset = self._lookup(document["harness"], document["version"])
        choices = document["choices"]
        if set(choices) != {s.key for s in preset.settings}:
            raise ValueError("Expected exactly the registered settings")
        patches = []
        for setting in preset.settings:
            option = _index(setting.choices, Choice).get(_key(choices[setting.key]))
            if option is None:
                raise ValueError("Unknown choice")
            patches.append(option.patch)
        return preset, overlay(preset.recipe, *patches)

    def loads(self, text):
        """Read a complete definition, rejecting duplicate names and unknown fields."""
        doc = json.loads(text, object_pairs_hook=_unique)
        self._compile(doc)
        return doc

    def preview(self, document):
        """Resolve trusted selectors and distribution metadata without starting factories."""
        _, recipe = self._compile(document)
        return preview(recipe, registry=self._registry, allowed=self._allowed, approved=self._approved)

    @contextmanager
    def open(self, document, *, expected=None):
        """Yield a scoped Assembly. A supplied lock must match declarations and actual bindings."""
        doc = deepcopy(document)
        preset, recipe = self._compile(doc)
        head = dict(schema=1, definition=doc, preset=digest(asdict(preset)))
        if expected is not None:
            if (not isinstance(expected, dict) or not isinstance(expected.get("assembly"), dict)
                    or any(expected.get(key) != value for key, value in head.items())):
                raise ValueError("Harness lock mismatch")
        lock = None if expected is None else expected["assembly"]
        with assemble(recipe, registry=self._registry, expected=lock,
                      allowed=self._allowed, approved=self._approved) as app:
            profile = self._defaults.bind(app.profile)
            plan = dict(head, assembly=app.lock, runtime=profile.build().fingerprint)
            if expected is not None and canonical(expected) != canonical(plan):
                raise ValueError("Harness lock mismatch")
            # Different presets may deliberately share one recipe. Do not exchange checkpoints.
            yield Assembly(replace(profile, name=profile.name + "/" + digest(plan)), plan)

    def lock(self, document, *, expected=None):
        """Build and immediately release the selected components, returning a portable lock."""
        with self.open(document, expected=expected) as app:
            return app.lock

    def run(self, document, task, *, expected=None, trace=None, **options):
        """Run with task-scoped resource cleanup, forwarding normal Harness.run options."""
        with self.open(document, expected=expected) as app:
            return app.profile.build(trace).run(task, **options)
