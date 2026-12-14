"""Pin the active assembly per request while validating and retiring replacements."""

from contextlib import ExitStack, contextmanager
from threading import Condition
from time import monotonic

from . import assemble


class Rollout:
    def __init__(self):
        self._gate = Condition()
        self._active = None
        self._inflight = {}
        self._closing = False
        self._cleaning = 0
        self.errors = []

    def _release(self, context):
        try:
            context.close()
        except Exception as error:
            with self._gate:
                self.errors.append(type(error).__name__)
        finally:
            with self._gate:
                self._cleaning -= 1
                self._gate.notify_all()

    def install(self, recipe, *, expected=None, registry=None, allowed=None, check=None):
        """Validate a candidate before the switch. Old jobs retain their original assembly."""
        retired = None
        with ExitStack() as stack:
            candidate = stack.enter_context(assemble(recipe, expected=expected, registry=registry, allowed=allowed))
            if check is not None and check(candidate) is not True:
                raise ValueError("Candidate acceptance failed")
            with self._gate:
                if self._closing:
                    raise RuntimeError("Rollout is closing")
                prior = self._active
                key = stack.pop_all()
                self._inflight[key] = 0
                self._active = (key, candidate)
                if prior and not self._inflight[prior[0]]:
                    retired = prior[0]
                    del self._inflight[retired]
                    self._cleaning += 1
        if retired:
            self._release(retired)
        return candidate.lock

    @contextmanager
    def lease(self):
        with self._gate:
            if self._closing or self._active is None:
                raise RuntimeError("No accepting profile")
            key, app = self._active
            self._inflight[key] += 1
        try:
            yield app
        finally:
            with self._gate:
                self._inflight[key] -= 1
                retire = not self._inflight[key] and (not self._active or self._active[0] is not key)
                if retire:
                    del self._inflight[key]
                    self._cleaning += 1
                self._gate.notify_all()
            if retire:
                self._release(key)

    def close(self, timeout=None):
        """Stop admission. Return False on drain timeout, without force-closing an active job."""
        deadline = None if timeout is None else monotonic() + timeout
        with self._gate:
            self._closing = True
            self._active = None
            ready = [key for key, count in self._inflight.items() if not count]
            for key in ready:
                del self._inflight[key]
                self._cleaning += 1
        for key in ready:
            self._release(key)
        with self._gate:
            return self._gate.wait_for(lambda: not self._inflight and not self._cleaning,
                                       None if deadline is None else max(0, deadline - monotonic()))
