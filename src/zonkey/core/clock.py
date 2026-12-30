"""Clocks (docs/design.md §6). The loop takes one, so tests can run without sleeping."""

from __future__ import annotations

import time
from typing import Protocol


class Clock(Protocol):
    def now(self) -> float:
        """Monotonic seconds, used for scheduling ticks and the age of values."""
        ...

    def sleep_until(self, t: float) -> None:
        """Block until ``now() >= t``. Returns at once if that time has passed."""
        ...

    def wall(self) -> float:
        """Seconds since the Unix epoch, for timestamps that are recorded."""
        ...


class SystemClock:
    def now(self) -> float:
        return time.monotonic()

    def sleep_until(self, t: float) -> None:
        delay = t - time.monotonic()
        if delay > 0:
            time.sleep(delay)

    def wall(self) -> float:
        return time.time()


class FakeClock:
    """A clock that only moves when told to. Sleeping advances it instantly."""

    def __init__(self, start: float = 0.0, wall_offset: float = 1_700_000_000.0) -> None:
        self.t = start
        self._wall_offset = wall_offset

    def now(self) -> float:
        return self.t

    def sleep_until(self, t: float) -> None:
        self.t = max(self.t, t)

    def wall(self) -> float:
        return self._wall_offset + self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds
