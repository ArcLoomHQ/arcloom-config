"""Compatibility path for callers of arcloom_config.inventory."""

from .locking.inventory import inventory

__all__ = ["inventory"]
