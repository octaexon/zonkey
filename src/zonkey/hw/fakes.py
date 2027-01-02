"""Fake hardware, for tests and for ``zonkey drive --fake-hardware``.

Each fake has ``from_args``, which builds it from the arguments of the real
driver it replaces (ignoring the ones that only matter to real hardware).
"""

from __future__ import annotations

import collections
import threading
import time
from typing import Any

import numpy as np

from zonkey.core.types import Frame
from zonkey.hw.interfaces import GamepadDisconnected, GamepadEvent


class FakePWM:
    """Records pulses instead of sending them."""

    is_fake = True

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.pulses: dict[int, int] = {}
        self.history: list[tuple[int, int]] = []
        self.started = self.stopped = False

    @classmethod
    def from_args(cls, **_: Any) -> FakePWM:
        return cls()

    def start(self) -> None:
        self.started = True

    def set_pulse_us(self, channel: int, us: int) -> None:
        with self._lock:
            self.pulses[channel] = us
            self.history.append((channel, us))

    def stop(self) -> None:
        self.stopped = True


class FakeCamera:
    """Produces a moving test pattern at the requested size and frame rate."""

    is_fake = True

    def __init__(self, resolution: tuple[int, int] = (160, 120), framerate: float = 20.0) -> None:
        self.resolution = resolution
        self.framerate = framerate
        self.frames = 0

    @classmethod
    def from_args(cls, **kwargs: Any) -> FakeCamera:
        return cls(
            resolution=kwargs.get("resolution", (160, 120)),
            framerate=kwargs.get("framerate", 20.0),
        )

    def read(self) -> Frame:
        if self.framerate > 0:
            time.sleep(1 / self.framerate)
        width, height = self.resolution
        x = (np.arange(width, dtype=np.uint16) + self.frames) % 256
        image = np.broadcast_to(x[None, :, None], (height, width, 3)).astype(np.uint8)
        self.frames += 1
        return Frame(time.monotonic(), image, "RGB")


class FakeGamepad:
    """Delivers events pushed by a test; can pretend to be disconnected."""

    is_fake = True

    def __init__(self) -> None:
        self._events: collections.deque[GamepadEvent] = collections.deque()
        self._ready = threading.Condition()
        self.connected = True

    @classmethod
    def from_args(cls, **_: Any) -> FakeGamepad:
        return cls()

    def push(self, control: str, value: float) -> None:
        with self._ready:
            self._events.append(GamepadEvent(control, value, time.monotonic()))
            self._ready.notify_all()

    def read(self, timeout: float) -> list[GamepadEvent]:
        with self._ready:
            if not self.connected:
                raise GamepadDisconnected("fake gamepad is disconnected")
            if not self._events:
                self._ready.wait(timeout)
            events = list(self._events)
            self._events.clear()
            return events
