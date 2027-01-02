"""The example car in cars/, on fake hardware."""

import time
from pathlib import Path

from zonkey.config import load_car
from zonkey.core import Part, Vehicle, wire
from zonkey.hw.fakes import FakeGamepad, FakePWM

EXAMPLE = Path(__file__).parent.parent / "cars" / "example.yml"


def test_example_car_loads_with_its_calibration() -> None:
    car = load_car(EXAMPLE)
    assert car.calibration == EXAMPLE.with_name("example.calibration.yml")
    servo = next(wp.part for wp in car.parts if wp.name == "steering")
    assert (servo.left_us, servo.center_us, servo.right_us) == (1709, 1455, 1200)  # type: ignore[attr-defined]


def test_example_car_drives_from_the_gamepad_and_stops_safely() -> None:
    car = load_car(EXAMPLE, fake_hardware=True)
    pwm, pad = car.hardware["pwm"], car.hardware["pad"]
    assert isinstance(pwm, FakePWM)
    assert isinstance(pad, FakeGamepad)

    vehicle: Vehicle = car.vehicle()
    pad.push("left_x", -1.0)  # full left
    pad.push("right_y", 1.0)  # full forward, scaled by max_forward 0.48
    started = time.monotonic()
    report = vehicle.run(rate_hz=100, max_ticks=30)
    assert time.monotonic() - started < 5
    assert report.stopped_by == "max ticks"

    steering = [us for ch, us in pwm.history if ch == 1]
    throttle = [us for ch, us in pwm.history if ch == 0]
    assert 1709 in steering  # full left reached the servo
    assert round(1506 + 0.48 * (1628 - 1506)) in throttle
    assert pwm.pulses == {0: 1506, 1: 1455}  # neutral and centred afterwards


def test_example_car_stops_when_the_controller_is_lost() -> None:
    car = load_car(EXAMPLE, fake_hardware=True)
    pwm, pad = car.hardware["pwm"], car.hardware["pad"]
    assert isinstance(pwm, FakePWM)
    assert isinstance(pad, FakeGamepad)

    class Unplug(Part):
        """Disconnects the fake controller after 10 ticks."""

        def __init__(self) -> None:
            self.ticks = 0

        def step(self) -> None:
            self.ticks += 1
            if self.ticks == 10:
                pad.connected = False

    pad.push("right_y", 1.0)
    vehicle = Vehicle([*car.parts, wire("unplug", Unplug())], hardware=car.hardware)
    vehicle.run(rate_hz=50, max_ticks=60)  # 1.2 s; the controller goes after 0.2 s

    throttle = [us for ch, us in pwm.history if ch == 0]
    forward = round(1506 + 0.48 * (1628 - 1506))
    assert forward in throttle  # it was driving
    assert throttle[-10:] == [1506] * 10  # stale controller (> 300 ms) → neutral
