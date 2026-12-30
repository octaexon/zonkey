"""Interactive PWM calibration for servos and ESCs (``zonkey calibrate``, docs/design.md §10.1).

For each calibration point of each part, the pulse is sent to the hardware as
it is nudged, so you can watch the car. Accepted values are written to the
car's calibration overlay.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import yaml

from zonkey.hw.interfaces import PULSE_MAX_US, PULSE_MIN_US, PWMOutput
from zonkey.parts.actuators import CalibrationPoint

KEYS = {",": -10, ".": 10, "<": -1, ">": 1, "[": -50, "]": 50}
HELP = (
    "keys:  , .  -/+10 µs    < >  -/+1 µs    [ ]  -/+50 µs    "
    "Enter accept    s keep the old value    q quit without saving"
)


@runtime_checkable
class Calibratable(Protocol):
    pwm: PWMOutput
    channel: int

    def calibration_points(self) -> list[CalibrationPoint]: ...

    def safe_state(self) -> None: ...


class Aborted(Exception):
    """The user quit; nothing should be saved."""


Echo = Callable[..., Any]


def calibrate_point(
    part: Calibratable, point: CalibrationPoint, getchar: Callable[[], str], echo: Echo
) -> int | None:
    """Find one pulse width interactively. Returns it, or None to keep the old value."""
    us = point.us
    echo(f"  {point.prompt}")
    while True:
        part.pwm.set_pulse_us(part.channel, us)
        echo(f"\r    {point.arg} = {us} µs   ", nl=False)
        key = getchar()
        if key in KEYS:
            us = max(PULSE_MIN_US, min(PULSE_MAX_US, us + KEYS[key]))
        elif key in ("\r", "\n"):
            echo("")
            return us
        elif key == "s":
            echo("  (kept)")
            return None
        elif key in ("q", "\x03", "\x1b"):
            echo("")
            raise Aborted


def calibrate_parts(
    parts: Sequence[tuple[str, Calibratable]], getchar: Callable[[], str], echo: Echo
) -> dict[str, dict[str, int]]:
    """Calibrate each part in turn. Returns the changed values, by part name.

    Every part is put in its safe state between points and when calibration
    ends, however it ends.
    """
    updates: dict[str, dict[str, int]] = {}
    echo(HELP)
    try:
        for name, part in parts:
            echo(f"\n{name} ({type(part).__name__}, PWM channel {part.channel})")
            part.safe_state()
            for point in part.calibration_points():
                us = calibrate_point(part, point, getchar, echo)
                if us is not None and us != point.us:
                    setattr(part, point.arg, us)  # later points and safe_state use it
                    updates.setdefault(name, {})[point.arg] = us
                part.safe_state()
    finally:
        for _, part in parts:
            part.safe_state()
    return updates


def write_calibration(path: Path, updates: Mapping[str, Mapping[str, int]]) -> None:
    """Merge ``updates`` into the calibration overlay at ``path`` (created if missing).

    Values already in the file are kept unless updated. Comments are not kept.
    """
    existing: Any = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None
    data: dict[str, dict[str, Any]] = dict(existing) if isinstance(existing, dict) else {}
    for name, values in updates.items():
        data[name] = {**(data.get(name) or {}), **values}
    header = (
        "# Calibration for this car, written by `zonkey calibrate`.\n"
        "# Each entry overrides the args of the part (or hardware) with that name.\n"
    )
    path.write_text(header + yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
