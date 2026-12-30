import time

import numpy as np
import pytest

from zonkey.hw import CameraSource, GamepadDisconnected, GamepadSource, PWMOutput
from zonkey.hw.fakes import FakeCamera, FakeGamepad, FakePWM
from zonkey.hw.pca9685 import PCA9685, duty_cycle
from zonkey.hw.pi_camera import PiCamera2


def test_fakes_satisfy_the_interfaces() -> None:
    assert isinstance(FakePWM(), PWMOutput)
    assert isinstance(FakeCamera(), CameraSource)
    assert isinstance(FakeGamepad(), GamepadSource)
    assert PCA9685.fake is FakePWM
    assert PiCamera2.fake is FakeCamera


def test_fake_pwm_records_pulses() -> None:
    pwm = FakePWM()
    pwm.set_pulse_us(1, 1500)
    pwm.set_pulse_us(1, 1600)
    assert pwm.pulses == {1: 1600}
    assert pwm.history == [(1, 1500), (1, 1600)]


def test_fake_camera_frames() -> None:
    cam = FakeCamera.from_args(resolution=(32, 24), framerate=0, ignored="x")
    a, b = cam.read(), cam.read()
    assert a.image.shape == (24, 32, 3)
    assert a.image.dtype == np.uint8
    assert not np.array_equal(a.image, b.image)  # it moves
    assert b.t >= a.t


def test_fake_gamepad() -> None:
    pad = FakeGamepad()
    started = time.monotonic()
    assert pad.read(timeout=0.05) == []
    assert time.monotonic() - started >= 0.04
    pad.push("cross", 1.0)
    assert [(e.control, e.value) for e in pad.read(timeout=1)] == [("cross", 1.0)]
    pad.connected = False
    with pytest.raises(GamepadDisconnected):
        pad.read(timeout=0)


@pytest.mark.parametrize(
    ("us", "hz", "expected"),
    [
        (1500, 50, round(1500 / 20000 * 0xFFFF)),
        (1500, 60, round(1500 / (1e6 / 60) * 0xFFFF)),
        (0, 60, 0),
    ],
)
def test_duty_cycle(us: int, hz: float, expected: int) -> None:
    assert duty_cycle(us, hz) == expected


def test_pca9685_checks_arguments_without_touching_hardware() -> None:
    PCA9685(address=0x40, frequency_hz=60)  # no I2C needed to construct
    with pytest.raises(ValueError, match="isn't a PCA9685 address"):
        PCA9685(address=0x20)
    with pytest.raises(ValueError, match="frequency_hz"):
        PCA9685(frequency_hz=5)
    with pytest.raises(RuntimeError, match="before start"):
        PCA9685().set_pulse_us(0, 1500)
    with pytest.raises(ValueError, match="channel must be 0-15"):
        PCA9685().set_pulse_us(16, 1500)


def test_pi_camera_checks_arguments_without_touching_hardware() -> None:
    PiCamera2(resolution=(160, 120), framerate=20)
    with pytest.raises(ValueError):
        PiCamera2(resolution=(0, 120))
    with pytest.raises(RuntimeError, match="before start"):
        PiCamera2().read()
