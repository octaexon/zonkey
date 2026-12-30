"""The watchdog (docs/design.md §7): makes actuators safe if a tick hangs."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

log = logging.getLogger(__name__)


class Watchdog:
    """Watches tick durations in real time, on its own thread.

    If one tick runs longer than ``timeout_s`` it calls ``on_trip`` once (which
    makes the actuators safe) and stays tripped; the vehicle then ends the run
    as soon as the slow tick returns. The watchdog uses real time even when the
    vehicle runs on a FakeClock, because a hang is a real-time event.
    """

    def __init__(self, timeout_s: float, on_trip: Callable[[], None]) -> None:
        if timeout_s <= 0:
            raise ValueError("watchdog timeout must be positive")
        self.timeout_s = timeout_s
        self._on_trip = on_trip
        self._lock = threading.Lock()
        self._tick_started: float | None = None
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None
        self.tripped = False

    def start(self) -> None:
        self._stopped.clear()
        self._thread = threading.Thread(target=self._watch, name="zonkey-watchdog", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None

    def tick_started(self) -> None:
        with self._lock:
            self._tick_started = time.monotonic()

    def tick_finished(self) -> None:
        with self._lock:
            self._tick_started = None

    def _watch(self) -> None:
        poll = min(self.timeout_s / 5, 0.05)
        while not self._stopped.wait(poll):
            with self._lock:
                started = self._tick_started
            if self.tripped or started is None:
                continue
            stalled = time.monotonic() - started
            if stalled > self.timeout_s:
                self.tripped = True
                log.error(
                    "watchdog: tick has run for %.0f ms (limit %.0f ms); making actuators safe",
                    stalled * 1000,
                    self.timeout_s * 1000,
                )
                try:
                    self._on_trip()
                except Exception:
                    log.exception("watchdog: making actuators safe failed")
