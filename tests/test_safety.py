import os
import signal
import time

import pytest
from fakes import Boom, Constant, Events, FakePWM, FakeServo, Interrupt, PWMServo

from zonkey.core import FakeClock, Part, PartError, Vehicle, WatchdogTripped, wire


def servo_car(events: list[str], *extra: Part) -> list:
    return [
        wire("a", Events("a", events)),
        wire("steer", Constant(0.7)),
        wire("servo", FakeServo(events)),
        *(wire(f"x{i}", p) for i, p in enumerate(extra)),
        wire("b", Events("b", events)),
    ]


def test_normal_run_order() -> None:
    events: list[str] = []
    Vehicle(servo_car(events), clock=FakeClock()).run(max_ticks=3)
    assert events == [
        "start a",
        "start servo",
        "safe servo",  # actuators are made safe before the first tick
        "start b",
        "safe servo",  # and again on the way out
        "stop b",
        "stop servo",
        "stop a",
    ]


def test_exception_in_step_makes_actuators_safe_and_reraises() -> None:
    events: list[str] = []
    servo_part = FakeServo(events)
    parts = [wire("steer", Constant(0.7)), wire("servo", servo_part), wire("boom", Boom(at=3))]
    with pytest.raises(PartError, match="part 'boom' failed in step\\(\\): boom in step"):
        Vehicle(parts, clock=FakeClock()).run()
    assert servo_part.steering == 0.0
    assert events[-2:] == ["safe servo", "stop servo"]


def test_ctrl_c_stops_cleanly() -> None:
    events: list[str] = []
    report = Vehicle(servo_car(events, Interrupt(at=2)), clock=FakeClock()).run()
    assert report.stopped_by == "interrupted"
    assert report.ticks == 1
    assert events[-4:] == ["safe servo", "stop b", "stop servo", "stop a"]


def test_failure_in_start_stops_what_was_started() -> None:
    events: list[str] = []
    parts = [
        wire("a", Events("a", events)),
        wire("steer", Constant(0.0)),
        wire("servo", FakeServo(events)),
        wire("boom", Boom(when="start")),
        wire("b", Events("b", events)),
    ]
    with pytest.raises(PartError, match="failed in start"):
        Vehicle(parts, clock=FakeClock()).run()
    assert "start b" not in events
    assert events[-3:] == ["safe servo", "stop servo", "stop a"]


def test_failure_in_stop_doesnt_prevent_the_rest() -> None:
    events: list[str] = []
    report = Vehicle(servo_car(events, Boom(when="stop")), clock=FakeClock()).run(max_ticks=2)
    assert report.stopped_by == "max ticks"
    assert events[-3:] == ["stop b", "stop servo", "stop a"]


def test_hardware_is_started_first_and_stopped_last() -> None:
    pwm = FakePWM()
    servo = PWMServo(pwm, channel=1, neutral_us=1500, span_us=400)
    vehicle = Vehicle(
        [wire("steer", Constant(0.5)), wire("servo", servo)],
        hardware={"pwm": pwm},
        clock=FakeClock(),
    )
    vehicle.run(max_ticks=1)
    assert pwm.started and pwm.stopped
    assert pwm.pulses == {1: 1500}  # 1700 while driving, neutral after


def test_watchdog_makes_actuators_safe_during_a_hang() -> None:
    pwm = FakePWM()
    seen_during_hang: list[int] = []

    class Hang(Part):
        def __init__(self) -> None:
            self.ticks = 0

        def step(self) -> None:
            self.ticks += 1
            if self.ticks == 2:
                pwm.pulses.clear()
                time.sleep(0.4)  # real time: the watchdog's limit below is 100 ms
                seen_during_hang.append(pwm.pulses.get(1, -1))

    parts = [
        wire("steer", Constant(1.0)),
        wire("servo", PWMServo(pwm, channel=1)),
        wire("hang", Hang()),
    ]
    with pytest.raises(WatchdogTripped):
        Vehicle(parts, clock=FakeClock(), watchdog_s=0.1).run()
    # the watchdog set neutral (1500) while the part was still hanging
    assert seen_during_hang == [1500]


def test_sigterm_stops_after_the_current_tick() -> None:
    class Terminate(Part):
        def __init__(self) -> None:
            self.ticks = 0

        def step(self) -> None:
            self.ticks += 1
            if self.ticks == 2:
                os.kill(os.getpid(), signal.SIGTERM)

    previous = signal.getsignal(signal.SIGTERM)
    events: list[str] = []
    report = Vehicle(servo_car(events, Terminate()), clock=FakeClock()).run()
    assert report.stopped_by == "stop requested"
    assert report.ticks == 2
    assert "safe servo" in events[-4:]
    assert signal.getsignal(signal.SIGTERM) == previous  # handler restored
