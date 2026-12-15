"""Factories import the optional package only when its entry point is selected."""

from pathlib import Path

from . import Factory


def make_state_store(directory):
    from arcloom_json_state import JsonStateStore

    return JsonStateStore(Path(directory))


def make_retry_policy():
    from arcloom_retry import RETRY_TRANSIENT

    return RETRY_TRANSIENT


def make_single_loop():
    from arcloom_single_tool import SingleToolLoop

    return SingleToolLoop()


def tracking_check():
    from arcloom_shipping import REQUIRE_TRACKING

    return REQUIRE_TRACKING


def citation_check():
    from arcloom_documents import REQUIRE_CITATION

    return REQUIRE_CITATION


state = Factory("state_store", "1", make_state_store)
retry = Factory("retry_policy", "1", make_retry_policy)
single = Factory("loop", "1", make_single_loop)
tracking = Factory("finish_checks", "1", tracking_check)
citation = Factory("finish_checks", "1", citation_check)
