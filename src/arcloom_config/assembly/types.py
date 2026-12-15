"""Stable factory and scoped assembly contracts."""

from dataclasses import dataclass
from typing import Callable

from arcloom import Profile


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
