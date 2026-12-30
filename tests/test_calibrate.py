from pathlib import Path

import pytest
import yaml

from zonkey.calibrate import Aborted, calibrate_parts, write_calibration
from zonkey.hw.fakes import FakePWM
from zonkey.parts.actuators import SteeringServo, ThrottleESC


def keys(*presses: str):  # type: ignore[no-untyped-def]
    it = iter("".join(presses))
    return lambda: next(it)


def quiet(*args: object, **kwargs: object) -> None:
    pass


def test_nudging_and_accepting_sets_values_and_moves_the_hardware() -> None:
    pwm = FakePWM()
    servo = SteeringServo(pwm, 1, left_us=1000, center_us=1500, right_us=2000)
    updates = calibrate_parts(
        [("steering", servo)],
        keys(
            "..>\r",  # centre: 1500 + 10 + 10 + 1
            "s",  # left: keep 1000
            "[<\r",  # right: 2000 - 50 - 1
        ),
        quiet,
    )
    assert updates == {"steering": {"center_us": 1521, "right_us": 1949}}
    assert (servo.center_us, servo.right_us) == (1521, 1949)
    assert (1, 1520) in pwm.history  # the pulse followed each key press
    assert pwm.pulses[1] == 1521  # safe (centred, with the new centre) at the end


def test_throttle_returns_to_neutral_between_points() -> None:
    pwm = FakePWM()
    esc = ThrottleESC(pwm, 0)
    calibrate_parts([("throttle", esc)], keys("\r", "]]\r", "\r"), quiet)
    i = pwm.history.index((0, 2100))
    assert pwm.history[i + 1] == (0, 1500)  # straight back to neutral after forward


def test_quitting_raises_and_leaves_the_car_safe() -> None:
    pwm = FakePWM()
    esc = ThrottleESC(pwm, 0)
    with pytest.raises(Aborted):
        calibrate_parts([("throttle", esc)], keys("\r", "]]]]", "q"), quiet)
    assert pwm.pulses[0] == 1500


def test_write_calibration_merges(tmp_path: Path) -> None:
    path = tmp_path / "car.calibration.yml"
    path.write_text("steering:\n  left_us: 1700\n  right_us: 1200\nother:\n  x: 1\n")
    write_calibration(path, {"steering": {"right_us": 1210}, "throttle": {"neutral_us": 1505}})
    text = path.read_text()
    assert text.startswith("# Calibration for this car")
    assert yaml.safe_load(text) == {
        "steering": {"left_us": 1700, "right_us": 1210},
        "other": {"x": 1},
        "throttle": {"neutral_us": 1505},
    }
