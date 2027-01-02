from pathlib import Path

import pytest
from fakes import FakePWM, PWMServo, Resolution

from zonkey.config import load_car
from zonkey.core import ConfigError, FakeClock

GOOD = """\
loop: { rate_hz: 50, watchdog_ms: 200 }

hardware:
  pwm: { type: "fakes:FakePWM", args: { address: 0x41 } }

parts:
  - name: steer
    type: "fakes:Constant"
    args: { value: 0.5 }

  - name: servo
    type: "fakes:PWMServo"
    args: { pwm: pwm, channel: 1, span_us: 400 }
"""


def write(tmp_path: Path, text: str, name: str = "car.yml") -> Path:
    path = tmp_path / name
    path.write_text(text)
    return path


def problems(path: Path, **kwargs: object) -> list[str]:
    with pytest.raises(ConfigError) as e:
        load_car(path, **kwargs)  # type: ignore[arg-type]
    return e.value.problems


def test_loads_a_car_and_resolves_hardware(tmp_path: Path) -> None:
    car = load_car(write(tmp_path, GOOD))
    assert car.loop.rate_hz == 50
    assert car.loop.watchdog_ms == 200
    pwm = car.hardware["pwm"]
    assert isinstance(pwm, FakePWM)
    assert pwm.address == 0x41
    servo = car.parts[1].part
    assert isinstance(servo, PWMServo)
    assert servo.pwm is pwm
    assert car.warnings == []
    assert car.calibration is None


def test_the_loaded_car_runs(tmp_path: Path) -> None:
    car = load_car(write(tmp_path, GOOD))
    report = car.run(clock=FakeClock(), max_ticks=100)
    assert report.ticks == 100
    pwm = car.hardware["pwm"]
    assert isinstance(pwm, FakePWM)
    assert pwm.started and pwm.stopped
    assert pwm.pulses == {1: 1500}  # neutral after the run


def test_args_are_validated_against_the_constructor(tmp_path: Path) -> None:
    text = GOOD.replace("channel: 1, span_us: 400", "chanel: 1, span_us: wide")
    found = problems(write(tmp_path, text))
    assert any(
        p.startswith(f"{tmp_path}/car.yml:13: part 'servo': unknown argument 'chanel'")
        for p in found
    )
    assert any("missing required argument 'channel'" in p for p in found)
    assert any("argument 'span_us': Input should be a valid integer" in p for p in found)


def test_lists_become_tuples(tmp_path: Path) -> None:
    car = load_car(
        write(
            tmp_path,
            "parts:\n"
            '  - { name: cam, type: "fakes:Resolution", args: { resolution: [160, 120] } }\n',
        )
    )
    cam = car.parts[0].part
    assert isinstance(cam, Resolution)
    assert cam.resolution == (160, 120)


def test_hardware_type_is_checked(tmp_path: Path) -> None:
    text = GOOD.replace('"fakes:FakePWM", args: { address: 0x41 }', '"fakes:NotAPWM"')
    assert problems(write(tmp_path, text)) == [
        f"{tmp_path}/car.yml:13: part 'servo': argument 'pwm' expects PWMOutput, "
        "but hardware 'pwm' is NotAPWM"
    ]


def test_failed_hardware_is_reported_once_at_each_use(tmp_path: Path) -> None:
    text = GOOD.replace("fakes:FakePWM", "fakes:Missing")
    found = problems(write(tmp_path, text))
    assert found[0] == (
        f"{tmp_path}/car.yml:4: hardware 'pwm': module 'fakes' has no attribute 'Missing'"
    )
    assert "refers to hardware 'pwm', which failed to load" in found[1]


def test_unknown_short_name(tmp_path: Path) -> None:
    text = GOOD.replace('"fakes:Constant"', "parts.Nope")
    assert "unknown type 'parts.Nope'" in problems(write(tmp_path, text))[0]


def test_type_that_isnt_a_part(tmp_path: Path) -> None:
    text = GOOD.replace('"fakes:Constant"', '"fakes:FakePWM"')
    assert "is not a subclass of zonkey.core.Part" in problems(write(tmp_path, text))[0]


def test_typos_in_the_file_format_point_at_the_line(tmp_path: Path) -> None:
    text = GOOD.replace("    args: { value: 0.5 }", "    args: { value: 0.5 }\n    ouputs: {}")
    assert problems(write(tmp_path, text)) == [
        f"{tmp_path}/car.yml:10: parts[0].ouputs: Extra inputs are not permitted"
    ]


def test_wiring_problems_point_at_the_part(tmp_path: Path) -> None:
    text = GOOD.replace("args: { pwm: pwm,", "inputs: { steering: wheel }\n    args: { pwm: pwm,")
    assert problems(write(tmp_path, text)) == [
        f"{tmp_path}/car.yml:11: part 'servo': input 'steering' reads channel 'wheel', "
        "which no part writes"
    ]


def test_invalid_yaml(tmp_path: Path) -> None:
    found = problems(write(tmp_path, "parts: [\n"))
    assert found[0].startswith(f"{tmp_path}/car.yml:2: invalid YAML")


def test_python_tags_are_rejected(tmp_path: Path) -> None:
    text = GOOD.replace("{ value: 0.5 }", "{ value: !!python/tuple [1, 2] }")
    assert "invalid YAML" in problems(write(tmp_path, text))[0]


def test_duplicate_keys_are_rejected(tmp_path: Path) -> None:
    text = GOOD.replace("{ value: 0.5 }", "{ value: 0.5, value: 0.6 }")
    assert "duplicate key 'value'" in problems(write(tmp_path, text))[0]


def test_calibration_overrides_args(tmp_path: Path) -> None:
    car_path = write(tmp_path, GOOD)
    write(tmp_path, "servo:\n  span_us: 350\npwm:\n  address: 0x42\n", "car.calibration.yml")
    car = load_car(car_path)
    assert car.calibration == tmp_path / "car.calibration.yml"
    servo = car.parts[1].part
    assert isinstance(servo, PWMServo)
    assert servo.span_us == 350
    assert servo.channel == 1  # untouched
    pwm = car.hardware["pwm"]
    assert isinstance(pwm, FakePWM)
    assert pwm.address == 0x42

    assert load_car(car_path, calibration=None).calibration is None


def test_calibration_errors_point_at_the_calibration_file(tmp_path: Path) -> None:
    car_path = write(tmp_path, GOOD)
    cal = write(tmp_path, "servo:\n  span_us: wide\nmotor:\n  x: 1\n", "car.calibration.yml")
    found = problems(car_path)
    assert found == [f"{cal}:3: no part or hardware named 'motor' in the car"]

    write(tmp_path, "servo:\n  span_us: wide\n", "car.calibration.yml")
    assert problems(car_path)[0].startswith(f"{cal}:2: part 'servo': argument 'span_us'")


def test_parts_can_live_next_to_the_car_file(tmp_path: Path) -> None:
    (tmp_path / "my_parts.py").write_text(
        "from dataclasses import dataclass\n"
        "from zonkey.core import Part\n\n"
        "@dataclass(frozen=True)\n"
        "class Out:\n    beep: int\n\n"
        "class Beeper(Part):\n"
        "    def step(self) -> Out:\n        return Out(1)\n"
    )
    car = load_car(write(tmp_path, 'parts:\n  - { name: b, type: "my_parts:Beeper" }\n'))
    assert type(car.parts[0].part).__name__ == "Beeper"
    assert str(tmp_path) not in __import__("sys").path  # the search path isn't left changed


def test_part_and_hardware_names_must_differ(tmp_path: Path) -> None:
    text = GOOD.replace("  - name: steer\n", "  - name: pwm\n")
    assert "same name as a hardware entry" in problems(write(tmp_path, text))[0]


def test_fake_hardware_replaces_drivers_after_checking_their_args(tmp_path: Path) -> None:
    text = """\
hardware:
  pwm: { type: hw.PCA9685, args: { address: 0x41 } }
parts:
  - { name: steer, type: "fakes:Constant", args: { value: 0.2 } }
  - { name: servo, type: parts.SteeringServo, args: { pwm: pwm, channel: 1 } }
"""
    from zonkey.hw.fakes import FakePWM as RealFakePWM
    from zonkey.hw.pca9685 import PCA9685

    path = write(tmp_path, text)
    assert isinstance(load_car(path).hardware["pwm"], PCA9685)
    car = load_car(path, fake_hardware=True)
    assert isinstance(car.hardware["pwm"], RealFakePWM)
    assert car.fake_hardware

    bad = write(tmp_path, text.replace("0x41", "0x20"), "bad.yml")
    assert "isn't a PCA9685 address" in problems(bad, fake_hardware=True)[0]


def test_driver_without_a_fake(tmp_path: Path) -> None:
    text = GOOD.replace('"fakes:FakePWM", args: { address: 0x41 }', '"fakes:NoFakePWM"')
    assert (
        "NoFakePWM has no fake to replace it"
        in problems(write(tmp_path, text), fake_hardware=True)[0]
    )
