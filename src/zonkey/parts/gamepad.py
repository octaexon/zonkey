"""The gamepad part: driving commands, the drive mode and the emergency stop."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

from zonkey.core.part import Part
from zonkey.core.threads import Worker
from zonkey.core.types import Command, Mode
from zonkey.hw.interfaces import GamepadDisconnected, GamepadEvent, GamepadSource

log = logging.getLogger(__name__)

#: The modes the mode button cycles through, in order.
MODES: tuple[Mode, ...] = ("user", "pilot_steer", "pilot")


@dataclass(frozen=True)
class GamepadOut:
    command: Command
    mode: Mode
    estop: bool


class Gamepad(Part):
    """Reads a GamepadSource on a background thread.

    - ``steering``/``throttle``: the axes that drive the car (stick right is
      +steering; with the PS3 mapping, right stick forward is +throttle).
    - ``mode_button`` cycles the mode: user → pilot_steer → pilot → user.
    - ``estop_button`` latches the emergency stop. ``reset_button`` clears it,
      but only while the throttle stick is centred, and returns to user mode.

    While the gamepad is disconnected the part outputs nothing, so its channels
    go stale and the arbiter stops the car. On reconnecting, the sticks start
    centred and the mode returns to user.
    """

    def __init__(
        self,
        source: GamepadSource,
        steering: str = "left_x",
        throttle: str = "right_y",
        mode_button: str = "triangle",
        estop_button: str = "cross",
        reset_button: str = "start",
        deadzone: float = 0.05,
        reconnect_s: float = 1.0,
    ) -> None:
        if not 0 <= deadzone < 1:
            raise ValueError("deadzone must be in [0, 1)")
        self.source = source
        self.steering_axis, self.throttle_axis = steering, throttle
        self.mode_button, self.estop_button, self.reset_button = (
            mode_button,
            estop_button,
            reset_button,
        )
        self.deadzone = deadzone
        self.reconnect_s = reconnect_s
        self._lock = threading.Lock()
        self._connected = False
        self._axes: dict[str, float] = {}
        self._mode = 0
        self._estop = False
        self._worker = Worker("gamepad", self._poll)

    def start(self) -> None:
        self._worker.start()

    def stop(self) -> None:
        self._worker.stop()

    def _poll(self) -> None:
        try:
            events = self.source.read(timeout=0.1)
        except GamepadDisconnected as e:
            with self._lock:
                was_connected, self._connected = self._connected, False
            if was_connected:
                log.warning("gamepad lost: %s", e)
            self._worker.stopping.wait(self.reconnect_s)
            return
        with self._lock:
            if not self._connected:
                self._connected = True
                self._axes.clear()
                self._mode = 0
            for event in events:
                self._handle(event)

    def handle(self, event: GamepadEvent) -> None:
        """Apply one event, as the background thread does. Marks the gamepad connected."""
        with self._lock:
            self._connected = True
            self._handle(event)

    def _handle(self, event: GamepadEvent) -> None:
        if event.control in (self.steering_axis, self.throttle_axis):
            self._axes[event.control] = event.value
            return
        if event.value < 0.5:
            return  # buttons act on press, not release
        if event.control == self.estop_button:
            if not self._estop:
                log.warning("emergency stop")
            self._estop = True
        elif event.control == self.reset_button:
            if self._estop and abs(self._axis(self.throttle_axis)) < self.deadzone:
                log.warning("emergency stop cleared")
                self._estop = False
                self._mode = 0
        elif event.control == self.mode_button:
            self._mode = (self._mode + 1) % len(MODES)
            log.info("mode: %s", MODES[self._mode])

    def _axis(self, name: str) -> float:
        value = self._axes.get(name, 0.0)
        return 0.0 if abs(value) < self.deadzone else value

    def step(self) -> GamepadOut | None:
        with self._lock:
            if not self._connected:
                return None
            command = Command(self._axis(self.steering_axis), self._axis(self.throttle_axis))
            return GamepadOut(command, MODES[self._mode], self._estop)
