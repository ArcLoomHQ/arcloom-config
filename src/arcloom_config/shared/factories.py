"""One local entry table and factory check for preview and activation."""

from arcloom.loops import ToolLoop
from arcloom.services import LocalExecutor

from ..assembly.types import Factory


BUILTINS = {
    ("loop", "tools"): Factory("loop", "1", ToolLoop),
    ("executor", "local"): Factory("executor", "1", LocalExecutor),
}


def check_factory(factory, slot, spec):
    if (factory.slot != slot or type(factory.api) is not int or factory.api != 1
            or not isinstance(factory.version, str) or not factory.version or not callable(factory.create)):
        raise ValueError(f"Invalid factory contract for {slot}/{spec['name']}")
    if spec.get("version", factory.version) != factory.version:
        raise ValueError(f"Component version mismatch: {slot}/{spec['name']}")
