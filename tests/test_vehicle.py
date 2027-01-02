import math
import time

import pytest
from fakes import (
    Counter,
    Doubler,
    Every,
    N,
    Recorder,
    RunningSum,
    SlowOnFakeClock,
    StaleRecorder,
)

from zonkey.core import FakeClock, Part, PartError, Stale, Vehicle, WiringError, wire


def test_a_thousand_ticks_on_a_fake_clock_run_instantly() -> None:
    rec = Recorder()
    clock = FakeClock()
    vehicle = Vehicle(
        [
            wire("count", Counter()),
            wire("double", Doubler(), inputs={"x": "n"}),
            wire("rec", rec, inputs={"value": "y"}),
        ],
        clock=clock,
    )
    started = time.perf_counter()
    report = vehicle.run(rate_hz=20, max_ticks=1000)
    assert time.perf_counter() - started < 2.0

    assert report.ticks == 1000
    assert report.stopped_by == "max ticks"
    assert report.overruns == 0
    assert rec.seen == [2 * n for n in range(1, 1001)]
    assert clock.now() == pytest.approx(1000 / 20)  # slept 50 ms per tick, on the fake clock
    assert report.parts["double"].calls == 1000


def test_wiring_is_checked_when_the_vehicle_is_built() -> None:
    with pytest.raises(WiringError):
        Vehicle([wire("double", Doubler())])


def test_prev_reads_the_previous_ticks_value() -> None:
    rec = Recorder()
    Vehicle(
        [
            wire("count", Counter()),
            wire("sum", RunningSum(), inputs={"x": "n", "last": "prev:y"}),
            wire("rec", rec, inputs={"value": "y"}),
        ],
        clock=FakeClock(),
    ).run(max_ticks=5)
    assert rec.seen == [1, 3, 6, 10, 15]


def test_returning_none_keeps_the_previous_value() -> None:
    rec = Recorder()
    report = Vehicle(
        [wire("every", Every(3)), wire("rec", rec, inputs={"value": "n"})], clock=FakeClock()
    ).run(max_ticks=7)
    # nothing is written until tick 3, so the recorder is skipped on ticks 1 and 2
    assert rec.seen == [3, 3, 3, 6, 6]
    assert report.parts["rec"].skipped == 2


def test_stale_inputs() -> None:
    rec = StaleRecorder()
    Vehicle(
        [
            wire("every", Every(4)),
            wire("rec", rec, inputs={"value": "n"}, max_age_ms={"value": 120}),
        ],
        clock=FakeClock(),
    ).run(rate_hz=20, max_ticks=10)  # 50 ms ticks; a new value every 200 ms

    assert rec.seen[0] == Stale(None, math.inf)  # ticks 1-3: never written
    assert rec.seen[3] == 4  # tick 4: fresh
    assert rec.seen[4] == 4  # tick 5: 50 ms old
    assert rec.seen[5] == 4  # tick 6: 100 ms old
    stale = rec.seen[6]  # tick 7: 150 ms > 120 ms
    assert isinstance(stale, Stale)
    assert stale.value == 4
    assert stale.age_s == pytest.approx(0.15)
    assert rec.seen[7] == 8


def test_overruns_start_the_next_tick_at_once() -> None:
    clock = FakeClock()
    report = Vehicle([wire("slow", SlowOnFakeClock(clock, 0.08))], clock=clock).run(
        rate_hz=20, max_ticks=10
    )
    assert report.overruns == 10
    assert clock.now() == pytest.approx(0.8)  # no catching up: just the time spent


def test_request_stop() -> None:
    class StopsAt3(Part):
        def __init__(self) -> None:
            self.vehicle: Vehicle | None = None
            self.ticks = 0

        def step(self) -> None:
            self.ticks += 1
            if self.ticks == 3 and self.vehicle:
                self.vehicle.request_stop()

    part = StopsAt3()
    vehicle = Vehicle([wire("p", part)], clock=FakeClock())
    part.vehicle = vehicle
    report = vehicle.run()
    assert report.ticks == 3
    assert report.stopped_by == "stop requested"


def test_profiler_reports_every_part() -> None:
    report = Vehicle(
        [wire("count", Counter()), wire("rec", Recorder(), inputs={"value": "n"})],
        clock=FakeClock(),
    ).run(max_ticks=50)
    assert set(report.parts) == {"count", "rec"}
    stats = report.parts["count"]
    assert stats.calls == 50
    assert 0 <= stats.p50_ms <= stats.p99_ms <= stats.max_ms
    assert "ran 50 ticks" in report.format()


def test_returning_the_wrong_type_is_an_error() -> None:
    class Liar(Counter):
        def step(self) -> N:
            return 42  # type: ignore[return-value]

    with pytest.raises(PartError, match="returned int, expected N"):
        Vehicle([wire("liar", Liar())], clock=FakeClock()).run(max_ticks=1)


def test_rejects_a_bad_rate() -> None:
    vehicle = Vehicle([wire("count", Counter())], clock=FakeClock())
    with pytest.raises(ValueError):
        vehicle.run(rate_hz=0)


def test_unconnected_inputs_get_their_default() -> None:
    rec = Recorder()
    Vehicle(
        [
            wire("count", Counter()),
            wire("sum", RunningSum(), inputs={"x": "n", "last": None}),  # last is always 0
            wire("rec", rec, inputs={"value": "y"}),
        ],
        clock=FakeClock(),
    ).run(max_ticks=3)
    assert rec.seen == [1, 2, 3]
