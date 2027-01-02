"""The arbiter: chooses between the driver's and the pilot's commands (docs/design.md §8)."""

from __future__ import annotations

import math

from zonkey.core.part import Part
from zonkey.core.types import Command, Mode, Stale

NEUTRAL = Command(0.0, 0.0)

# The pilot input's default, so an unconnected pilot (``pilot: null``) counts as
# one that has never sent a command, and the pilot modes stop the car.
NO_PILOT: Stale[Command] = Stale(None, math.inf)


def _clamp(x: float, limit: float = 1.0) -> float:
    return max(-limit, min(limit, x))


class Arbiter(Part):
    """Outputs the command to drive with, as ``steering`` and ``throttle``.

    | mode        | steering | throttle                           |
    |-------------|----------|------------------------------------|
    | user        | user     | user                               |
    | pilot_steer | pilot    | user                               |
    | pilot       | pilot    | pilot, capped at max_pilot_throttle |
    | stopped     | 0        | 0                                  |

    Whatever the mode, the car stops (neutral) when the emergency stop is set or
    the user's command is stale (the controller is lost). In the pilot modes it
    also stops if the pilot's command is stale. ``pilot`` may be left unconnected
    (``pilot: null``) until a car has a pilot; the pilot modes then stop the car.
    """

    def __init__(self, max_pilot_throttle: float = 0.4) -> None:
        if not 0 <= max_pilot_throttle <= 1:
            raise ValueError("max_pilot_throttle must be between 0 and 1")
        self.max_pilot_throttle = max_pilot_throttle

    def step(
        self,
        user: Command | Stale[Command],
        pilot: Command | Stale[Command] = NO_PILOT,
        mode: Mode = "user",
        estop: bool = False,
    ) -> Command:
        if estop or mode == "stopped" or isinstance(user, Stale):
            return NEUTRAL
        if mode == "user":
            return Command(_clamp(user.steering), _clamp(user.throttle))
        if isinstance(pilot, Stale):
            return NEUTRAL
        if mode == "pilot_steer":
            return Command(_clamp(pilot.steering), _clamp(user.throttle))
        return Command(_clamp(pilot.steering), _clamp(pilot.throttle, self.max_pilot_throttle))
