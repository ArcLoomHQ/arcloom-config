"""Factories import the optional package only when its entry point is selected."""

from pathlib import Path

from . import Factory


def _state(directory):
    from arcloom_json_state import JsonStateStore

    return JsonStateStore(Path(directory))


def _retry():
    from arcloom_retry import RETRY_TRANSIENT

    return RETRY_TRANSIENT


def _single():
    from arcloom_single_tool import SingleToolLoop

    return SingleToolLoop()


def _tracking():
    from arcloom_shipping import REQUIRE_TRACKING

    return REQUIRE_TRACKING


def _citation():
    from arcloom_documents import REQUIRE_CITATION

    return REQUIRE_CITATION


state = Factory("state_store", "1", _state)
retry = Factory("retry_policy", "1", _retry)
single = Factory("loop", "1", _single)
tracking = Factory("finish_checks", "1", _tracking)
citation = Factory("finish_checks", "1", _citation)
