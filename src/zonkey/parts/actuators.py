"""Steering servo and throttle ESC on a PWMOutput (docs/design.md §9)."""

from __future__ import annotations

from dataclasses import dataclass

from zonkey.core.part import Actuator
from zonkey.hw.interfaces import PULSE_MAX_US, PULSE_MIN_US, PWMOutput


@dataclass(frozen=True)
class CalibrationPoint:
    """One pulse width ``zonkey calibrate`` asks for: the argument it sets, and what to look for."""

    arg: str
    prompt: str
    us: int


def pulse_for(x: float, low_us: int, mid_us: int, high_us: int) -> int:
    """Map x in [-1, 1] to a pulse: -1 → low, 0 → mid, 1 → high, linear on each side."""
    x = max(-1.0, min(1.0, x))
    return round(mid_us + x * ((high_us - mid_us) if x >= 0 else (mid_us - low_us)))


def _check_pulses(owner: str, **pulses: int) -> None:
    for name, us in pulses.items():
        if not PULSE_MIN_US <= us <= PULSE_MAX_US:
            raise ValueError(
                f"{owner}: {name}={us} is outside {PULSE_MIN_US}-{PULSE_MAX_US} microseconds"
            )


class SteeringServo(Actuator):
    """steering -1 → ``left_us``, 0 → ``center_us``, 1 → ``right_us``.

    Which of left and right is the larger pulse depends on the servo and its
    linkage; ``zonkey calibrate`` finds all three.
    """

    def __init__(
        self,
        pwm: PWMOutput,
        channel: int,
        left_us: int = 1000,
        center_us: int = 1500,
        right_us: int = 2000,
    ) -> None:
        _check_pulses("SteeringServo", left_us=left_us, center_us=center_us, right_us=right_us)
        self.pwm, self.channel = pwm, channel
        self.left_us, self.center_us, self.right_us = left_us, center_us, right_us

    def step(self, steering: float) -> None:
        self.pwm.set_pulse_us(
            self.channel, pulse_for(steering, self.left_us, self.center_us, self.right_us)
        )

    def safe_state(self) -> None:
        self.pwm.set_pulse_us(self.channel, self.center_us)

    def calibration_points(self) -> list[CalibrationPoint]:
        return [
            CalibrationPoint("center_us", "centre: wheels pointing straight ahead", self.center_us),
            CalibrationPoint("left_us", "full left: as far as the steering goes", self.left_us),
            CalibrationPoint("right_us", "full right: as far as the steering goes", self.right_us),
        ]


class ThrottleESC(Actuator):
    """throttle -1 → ``reverse_us``, 0 → ``neutral_us``, 1 → ``forward_us``.

    ``max_forward`` and ``max_reverse`` scale the throttle before it is mapped,
    so a calibrated full range can be driven at a gentler speed.
    """

    def __init__(
        self,
        pwm: PWMOutput,
        channel: int,
        reverse_us: int = 1000,
        neutral_us: int = 1500,
        forward_us: int = 2000,
        max_forward: float = 0.3,
        max_reverse: float = 0.3,
    ) -> None:
        _check_pulses(
            "ThrottleESC", reverse_us=reverse_us, neutral_us=neutral_us, forward_us=forward_us
        )
        for name, limit in (("max_forward", max_forward), ("max_reverse", max_reverse)):
            if not 0 <= limit <= 1:
                raise ValueError(f"ThrottleESC: {name} must be between 0 and 1")
        self.pwm, self.channel = pwm, channel
        self.reverse_us, self.neutral_us, self.forward_us = reverse_us, neutral_us, forward_us
        self.max_forward, self.max_reverse = max_forward, max_reverse

    def step(self, throttle: float) -> None:
        throttle = max(-1.0, min(1.0, throttle))
        scaled = throttle * (self.max_forward if throttle >= 0 else self.max_reverse)
        self.pwm.set_pulse_us(
            self.channel, pulse_for(scaled, self.reverse_us, self.neutral_us, self.forward_us)
        )

    def safe_state(self) -> None:
        self.pwm.set_pulse_us(self.channel, self.neutral_us)

    def calibration_points(self) -> list[CalibrationPoint]:
        return [
            CalibrationPoint("neutral_us", "neutral: the motor doesn't turn", self.neutral_us),
            CalibrationPoint("forward_us", "full forward (WHEELS OFF THE GROUND)", self.forward_us),
            CalibrationPoint(
                "reverse_us",
                "full reverse (many ESCs need neutral, then reverse twice)",
                self.reverse_us,
            ),
        ]
