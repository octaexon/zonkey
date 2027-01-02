import math
import time

import pytest

from zonkey.core import Command, Stale, describe
from zonkey.hw.fakes import FakeCamera, FakeGamepad, FakePWM
from zonkey.hw.interfaces import GamepadEvent
from zonkey.parts.actuators import SteeringServo, ThrottleESC, pulse_for
from zonkey.parts.arbiter import NEUTRAL, Arbiter
from zonkey.parts.camera import Camera
from zonkey.parts.gamepad import Gamepad

STALE = Stale(None, math.inf)


# -- arbiter ------------------------------------------------------------------

U = Command(-0.5, 0.6)
P = Command(0.25, 0.9)


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("user", U),
        ("pilot_steer", Command(0.25, 0.6)),
        ("pilot", Command(0.25, 0.4)),  # capped at max_pilot_throttle
        ("stopped", NEUTRAL),
    ],
)
def test_arbiter_modes(mode: str, expected: Command) -> None:
    assert Arbiter(max_pilot_throttle=0.4).step(U, P, mode, False) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize("mode", ["user", "pilot_steer", "pilot"])
def test_arbiter_stops_on_estop_or_lost_controller(mode: str) -> None:
    a = Arbiter()
    assert a.step(U, P, mode, True) == NEUTRAL  # type: ignore[arg-type]
    assert a.step(Stale(U, 0.5), P, mode, False) == NEUTRAL  # type: ignore[arg-type]
    assert a.step(STALE, P, mode, False) == NEUTRAL  # type: ignore[arg-type]


def test_arbiter_pilot_modes_stop_without_a_pilot() -> None:
    a = Arbiter()
    assert a.step(U, Stale(P, 1.0), "pilot", False) == NEUTRAL
    assert a.step(U, Stale(P, 1.0), "pilot_steer", False) == NEUTRAL
    # unconnected pilot (pilot: null): both pilot modes stop, not just full pilot
    assert a.step(U, mode="pilot") == NEUTRAL
    assert a.step(U, mode="pilot_steer") == NEUTRAL
    assert a.step(Command(2, -3)) == Command(1, -1)  # clamped


def test_arbiter_ports() -> None:
    spec = describe(Arbiter)
    assert set(spec.inputs) == {"user", "pilot", "mode", "estop"}
    assert set(spec.outputs) == {"steering", "throttle"}
    with pytest.raises(ValueError):
        Arbiter(max_pilot_throttle=1.5)


# -- actuators ----------------------------------------------------------------


def test_pulse_for_is_linear_on_each_side() -> None:
    assert pulse_for(-1, 1000, 1400, 2000) == 1000
    assert pulse_for(-0.5, 1000, 1400, 2000) == 1200
    assert pulse_for(0, 1000, 1400, 2000) == 1400
    assert pulse_for(0.5, 1000, 1400, 2000) == 1700
    assert pulse_for(3, 1000, 1400, 2000) == 2000
    # reversed servos: left may be the larger pulse
    assert pulse_for(-1, 1709, 1455, 1200) == 1709
    assert pulse_for(1, 1709, 1455, 1200) == 1200


def test_steering_servo() -> None:
    pwm = FakePWM()
    servo = SteeringServo(pwm, channel=1, left_us=1709, center_us=1455, right_us=1200)
    servo.step(-1.0)
    assert pwm.pulses[1] == 1709
    servo.safe_state()
    assert pwm.pulses[1] == 1455
    assert [p.arg for p in servo.calibration_points()] == ["center_us", "left_us", "right_us"]
    with pytest.raises(ValueError, match="left_us=3000 is outside"):
        SteeringServo(pwm, 1, left_us=3000)


def test_throttle_esc_scales_and_limits() -> None:
    pwm = FakePWM()
    esc = ThrottleESC(pwm, 0, 1424, 1506, 1628, max_forward=0.5, max_reverse=1.0)
    esc.step(1.0)
    assert pwm.pulses[0] == 1567  # half of the way to full forward
    esc.step(-1.0)
    assert pwm.pulses[0] == 1424
    esc.step(5.0)
    assert pwm.pulses[0] == 1567
    esc.safe_state()
    assert pwm.pulses[0] == 1506
    with pytest.raises(ValueError, match="max_forward"):
        ThrottleESC(pwm, 0, max_forward=2)


# -- camera -------------------------------------------------------------------


def test_camera_outputs_each_frame_once() -> None:
    cam = Camera(FakeCamera(resolution=(8, 6), framerate=100))
    assert cam.step() is None  # not started: nothing yet
    cam.start()
    try:
        deadline = time.monotonic() + 2
        out = None
        while out is None and time.monotonic() < deadline:
            out = cam.step()
            time.sleep(0.005)
        assert out is not None
        assert out.frame.image.shape == (6, 8, 3)
        # straight away there's no newer frame (they come every 10 ms)
        assert cam.step() is None
    finally:
        cam.stop()


# -- gamepad ------------------------------------------------------------------


def ev(control: str, value: float) -> GamepadEvent:
    return GamepadEvent(control, value, 0.0)


def test_gamepad_outputs_nothing_until_connected() -> None:
    pad = Gamepad(FakeGamepad())
    assert pad.step() is None
    pad.handle(ev("left_x", 0.5))
    out = pad.step()
    assert out is not None
    assert out.command == Command(0.5, 0.0)
    assert (out.mode, out.estop) == ("user", False)


def test_gamepad_deadzone_and_modes() -> None:
    pad = Gamepad(FakeGamepad(), deadzone=0.1)
    pad.handle(ev("left_x", 0.05))
    pad.handle(ev("right_y", -0.7))
    for _ in range(2):
        pad.handle(ev("triangle", 1.0))
        pad.handle(ev("triangle", 0.0))  # releases do nothing
    out = pad.step()
    assert out is not None
    assert out.command == Command(0.0, -0.7)
    assert out.mode == "pilot"
    pad.handle(ev("triangle", 1.0))
    assert pad.step().mode == "user"  # type: ignore[union-attr]


def test_gamepad_estop_latches_and_resets_only_with_throttle_centred() -> None:
    pad = Gamepad(FakeGamepad())
    pad.handle(ev("triangle", 1.0))  # pilot_steer
    pad.handle(ev("cross", 1.0))
    pad.handle(ev("cross", 0.0))
    assert pad.step().estop  # type: ignore[union-attr]
    pad.handle(ev("right_y", 0.8))
    pad.handle(ev("start", 1.0))
    assert pad.step().estop  # type: ignore[union-attr]  # throttle not centred: still stopped
    pad.handle(ev("right_y", 0.0))
    pad.handle(ev("start", 1.0))
    out = pad.step()
    assert out is not None
    assert not out.estop
    assert out.mode == "user"


def test_gamepad_thread_follows_connection() -> None:
    source = FakeGamepad()
    pad = Gamepad(source, reconnect_s=0.01)
    pad.start()
    try:
        source.push("left_x", -0.4)
        assert _eventually(lambda: (o := pad.step()) is not None and o.command.steering == -0.4)
        source.connected = False
        assert _eventually(lambda: pad.step() is None)
        source.connected = True
        source.push("right_y", 0.0)
        out = None

        def reconnected() -> bool:
            nonlocal out
            out = pad.step()
            return out is not None

        assert _eventually(reconnected)
        assert out is not None
        assert out.command.steering == 0.0  # sticks start centred after reconnecting
    finally:
        pad.stop()


def _eventually(condition, timeout: float = 2.0) -> bool:  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.005)
    return False
