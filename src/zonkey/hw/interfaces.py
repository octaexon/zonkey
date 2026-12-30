"""The interfaces parts depend on. Each has a real driver and a fake."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from zonkey.core.types import Frame

PULSE_MIN_US = 500
PULSE_MAX_US = 2500


@runtime_checkable
class PWMOutput(Protocol):
    def set_pulse_us(self, channel: int, us: int) -> None:
        """Output pulses ``us`` microseconds wide on ``channel``. Safe to call from any thread."""
        ...


@runtime_checkable
class CameraSource(Protocol):
    def read(self) -> Frame:
        """Block until the next frame is ready and return it. Called from one thread."""
        ...


@dataclass(frozen=True)
class GamepadEvent:
    """A change to one control, by its name in the gamepad mapping (for example 'left_x').

    Axes are normalised to [-1, 1]; buttons are 1.0 when pressed and 0.0 when released.
    """

    control: str
    value: float
    t: float


class GamepadDisconnected(OSError):
    """The gamepad isn't connected (yet, or any more)."""


@runtime_checkable
class GamepadSource(Protocol):
    def read(self, timeout: float) -> list[GamepadEvent]:
        """Events that arrive within ``timeout`` seconds (maybe none).

        Raises GamepadDisconnected if the gamepad isn't connected; calling again
        later tries to reconnect.
        """
        ...
