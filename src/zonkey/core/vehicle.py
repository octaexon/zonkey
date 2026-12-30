"""The vehicle: runs wired parts in a fixed-rate loop, safely (docs/design.md §6 and §7)."""

from __future__ import annotations

import logging
import math
import signal
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from zonkey.core.channels import Channels, Sample
from zonkey.core.clock import Clock, SystemClock
from zonkey.core.errors import PartError, WatchdogTripped
from zonkey.core.graph import WiredPart, check
from zonkey.core.part import Actuator
from zonkey.core.profiler import PartStats, Profiler, format_stats
from zonkey.core.safety import Watchdog
from zonkey.core.types import Stale, accepts_stale, type_name

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RunReport:
    ticks: int
    overruns: int  # ticks that took longer than their slot
    elapsed_s: float  # by the vehicle's clock
    stopped_by: str  # "max ticks", "stop requested", "interrupted", "watchdog" or "error"
    parts: Mapping[str, PartStats]

    def format(self) -> str:
        head = (
            f"ran {self.ticks} ticks in {self.elapsed_s:.2f} s "
            f"(stopped by: {self.stopped_by}; overruns: {self.overruns})"
        )
        return f"{head}\n{format_stats(self.parts)}"


class Vehicle:
    """Owns the parts, the channels, the clock and the safety machinery.

    The wiring is checked when the vehicle is created. ``run`` starts hardware
    and parts, runs ticks, and on any exit (normal, Ctrl-C, SIGTERM, an
    exception or a watchdog trip) makes every actuator safe, then stops parts
    and hardware in reverse order.
    """

    def __init__(
        self,
        parts: Sequence[WiredPart],
        *,
        hardware: Mapping[str, object] | None = None,
        clock: Clock | None = None,
        watchdog_s: float | None = 0.25,
    ) -> None:
        self.parts = list(parts)
        self.warnings = check(self.parts)
        for w in self.warnings:
            log.warning(w)
        self.hardware = dict(hardware or {})
        self.clock: Clock = clock or SystemClock()
        self.watchdog_s = watchdog_s
        self._stop = threading.Event()
        self._prev_channels = sorted(
            {b.channel for wp in self.parts for b in wp.inputs.values() if b.prev and b.channel}
        )
        self._running = False

    def request_stop(self) -> None:
        """Ask the loop to finish after the current tick. Safe to call from any thread."""
        self._stop.set()

    def run(self, rate_hz: float = 20.0, max_ticks: int | None = None) -> RunReport:
        """Run the loop until stopped, or for ``max_ticks`` ticks. Re-raises part errors."""
        if rate_hz <= 0:
            raise ValueError("rate_hz must be positive")
        if self._running:
            raise RuntimeError("vehicle is already running")
        self._running = True
        self._stop.clear()

        channels = Channels()
        prev: dict[str, Sample] = {}
        profiler = Profiler(wp.name for wp in self.parts)
        started_hw: list[object] = []
        started: list[WiredPart] = []
        watchdog = (
            Watchdog(self.watchdog_s, lambda: self._make_safe(self.parts))
            if self.watchdog_s
            else None
        )
        ticks = overruns = 0
        stopped_by = "error"
        t0 = self.clock.now()
        restore_sigterm = self._install_sigterm()
        try:
            self._start(started_hw, started)
            if watchdog:
                watchdog.start()
            period = 1.0 / rate_hz
            next_tick = self.clock.now()
            while True:
                if self._stop.is_set():
                    stopped_by = "stop requested"
                    break
                if max_ticks is not None and ticks >= max_ticks:
                    stopped_by = "max ticks"
                    break
                if watchdog:
                    watchdog.tick_started()
                self._tick(self.clock.now(), channels, prev, profiler)
                if watchdog:
                    watchdog.tick_finished()
                    if watchdog.tripped:
                        stopped_by = "watchdog"
                        raise WatchdogTripped(
                            f"a tick took longer than {watchdog.timeout_s * 1000:.0f} ms"
                        )
                ticks += 1
                next_tick += period
                now = self.clock.now()
                if now > next_tick:
                    overruns += 1
                    next_tick = now  # start the next tick at once; never queue ticks to catch up
                else:
                    self.clock.sleep_until(next_tick)
        except KeyboardInterrupt:
            stopped_by = "interrupted"
        finally:
            if watchdog:
                watchdog.stop()
            self._shutdown(started, started_hw)
            restore_sigterm()
            self._running = False
            report = RunReport(ticks, overruns, self.clock.now() - t0, stopped_by, profiler.stats())
            log.info(report.format())
        return report

    # -- lifecycle -------------------------------------------------------

    def _start(self, started_hw: list[object], started: list[WiredPart]) -> None:
        for name, hw in self.hardware.items():
            start = getattr(hw, "start", None)
            if callable(start):
                started_hw.append(hw)  # recorded first, so a half-started driver is still stopped
                log.info("starting hardware '%s'", name)
                start()
        for wp in self.parts:
            started.append(wp)
            log.info("starting part '%s'", wp.name)
            try:
                wp.part.start()
                if isinstance(wp.part, Actuator):
                    wp.part.safe_state()
            except Exception as e:
                raise PartError(f"part '{wp.name}' failed in start(): {e}") from e

    def _make_safe(self, parts: Sequence[WiredPart]) -> None:
        for wp in parts:
            if isinstance(wp.part, Actuator):
                try:
                    wp.part.safe_state()
                except Exception:
                    log.exception("part '%s': safe_state() failed", wp.name)

    def _shutdown(self, started: list[WiredPart], started_hw: list[object]) -> None:
        self._make_safe(started)
        for wp in reversed(started):
            try:
                wp.part.stop()
            except Exception:
                log.exception("part '%s': stop() failed", wp.name)
        for hw in reversed(started_hw):
            stop = getattr(hw, "stop", None)
            if callable(stop):
                try:
                    stop()
                except Exception:
                    log.exception("hardware %r: stop() failed", hw)

    def _install_sigterm(self) -> Callable[[], None]:
        """Treat SIGTERM like a stop request, so `kill` and systemd stop the car cleanly."""
        if threading.current_thread() is not threading.main_thread():
            return lambda: None
        previous = signal.getsignal(signal.SIGTERM)

        def handler(signum: int, frame: Any) -> None:
            log.warning("SIGTERM received; stopping after this tick")
            self.request_stop()

        signal.signal(signal.SIGTERM, handler)

        def restore() -> None:
            signal.signal(signal.SIGTERM, previous if previous is not None else signal.SIG_DFL)

        return restore

    # -- one tick --------------------------------------------------------

    def _tick(
        self, now: float, channels: Channels, prev: dict[str, Sample], profiler: Profiler
    ) -> None:
        for wp in self.parts:
            kwargs = self._gather(wp, now, channels, prev)
            if kwargs is None:
                profiler.skip(wp.name)
                continue
            started = time.perf_counter()
            try:
                result = wp.part.step(**kwargs)
            except Exception as e:
                raise PartError(f"part '{wp.name}' failed in step(): {e}") from e
            profiler.record(wp.name, time.perf_counter() - started)
            self._publish(wp, result, now, channels)
        prev.update(channels.snapshot(self._prev_channels))

    def _gather(
        self, wp: WiredPart, now: float, channels: Channels, prev: Mapping[str, Sample]
    ) -> dict[str, Any] | None:
        """The keyword arguments for one step, or None to skip the part this tick."""
        kwargs: dict[str, Any] = {}
        for port, binding in wp.inputs.items():
            p = wp.spec.inputs[port]
            if binding.channel is None:
                sample = None  # unconnected
            elif binding.prev:
                sample = prev.get(binding.channel)
            else:
                sample = channels.read(binding.channel)
            if sample is None:  # unconnected, or nothing written yet
                if p.has_default:
                    kwargs[port] = p.default
                elif accepts_stale(p.type):
                    kwargs[port] = Stale(None, math.inf)
                else:
                    return None
                continue
            age = now - sample.t
            if binding.max_age_s is not None and age > binding.max_age_s:
                kwargs[port] = Stale(sample.value, age)
            else:
                kwargs[port] = sample.value
        return kwargs

    def _publish(self, wp: WiredPart, result: Any, now: float, channels: Channels) -> None:
        if result is None:
            return  # nothing new this tick
        out_type = wp.spec.output_type
        if out_type is None:
            raise PartError(
                f"part '{wp.name}': step() returned {type_name(type(result))} "
                "but is declared to return None"
            )
        if not isinstance(result, out_type):
            raise PartError(
                f"part '{wp.name}': step() returned {type_name(type(result))}, "
                f"expected {out_type.__qualname__}"
            )
        for port, channel in wp.outputs.items():
            value = getattr(result, port)
            if value is not None:
                channels.write(channel, value, now)
