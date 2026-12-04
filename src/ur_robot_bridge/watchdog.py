"""Stop motion when targets stop arriving.

Times are passed in by the caller, in seconds from a monotonic clock, which
keeps the watchdog easy to test.
"""

from __future__ import annotations


class Watchdog:
    def __init__(self, timeout_s: float) -> None:
        if timeout_s <= 0:
            raise ValueError("timeout_s must be greater than 0")
        self.timeout_s = timeout_s
        self._last: float | None = None

    @property
    def armed(self) -> bool:
        return self._last is not None

    def feed(self, now: float) -> None:
        self._last = now

    def disarm(self) -> None:
        self._last = None

    def expired(self, now: float) -> bool:
        """True once the watchdog is armed and has not been fed for timeout_s."""
        return self._last is not None and now - self._last > self.timeout_s
