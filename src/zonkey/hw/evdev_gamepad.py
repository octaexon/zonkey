"""Gamepads through Linux evdev (python-evdev), with a YAML mapping from codes to names.

The mapping and the event translation are plain Python, so they can be checked
and tested on any machine. Only ``start``/``read`` need Linux and python-evdev.
"""

from __future__ import annotations

import contextlib
import importlib.resources
import logging
import select
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from zonkey.hw.evcodes import ABS, BTN, EV_ABS, EV_KEY
from zonkey.hw.fakes import FakeGamepad
from zonkey.hw.interfaces import GamepadDisconnected, GamepadEvent

log = logging.getLogger(__name__)


# -- mappings ----------------------------------------------------------------


class _Axis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str | int
    invert: bool = False


class _MappingFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    axes: dict[str, _Axis] = Field(default_factory=dict)
    buttons: dict[str, str | int] = Field(default_factory=dict)


@dataclass(frozen=True)
class GamepadMapping:
    """A gamepad mapping: device-name pattern, and event codes → control names."""

    name: str
    axes: dict[int, tuple[str, bool]]  # ABS code -> (control, invert)
    buttons: dict[int, str]  # KEY code -> control

    @property
    def controls(self) -> list[str]:
        return [c for c, _ in self.axes.values()] + list(self.buttons.values())


def _code(value: str | int, table: Mapping[str, int], kind: str) -> int:
    if isinstance(value, int):
        return value
    if value not in table:
        raise ValueError(f"unknown {kind} code '{value}' (known: {', '.join(table)})")
    return table[value]


def load_mapping(mapping: str | Path) -> GamepadMapping:
    """Load a built-in mapping by name ('ps3') or a mapping file by path."""
    if isinstance(mapping, str) and "/" not in mapping and not mapping.endswith((".yml", ".yaml")):
        resource = importlib.resources.files("zonkey.gamepads") / f"{mapping}.yml"
        if not resource.is_file():
            known = sorted(
                p.name.removesuffix(".yml")
                for p in importlib.resources.files("zonkey.gamepads").iterdir()
                if p.name.endswith(".yml")
            )
            raise ValueError(f"no built-in gamepad mapping '{mapping}' (built-in: {known})")
        text, origin = resource.read_text(encoding="utf-8"), f"built-in mapping '{mapping}'"
    else:
        path = Path(mapping)
        try:
            text, origin = path.read_text(encoding="utf-8"), str(path)
        except OSError as e:
            raise ValueError(f"cannot read gamepad mapping {path}: {e.strerror or e}") from None
    try:
        parsed = _MappingFile.model_validate(yaml.safe_load(text))
    except (yaml.YAMLError, ValidationError) as e:
        raise ValueError(f"invalid gamepad mapping ({origin}): {e}") from None

    axes = {_code(a.code, ABS, "axis"): (control, a.invert) for control, a in parsed.axes.items()}
    buttons = {_code(code, BTN, "button"): control for control, code in parsed.buttons.items()}
    names = [c for c, _ in axes.values()] + list(buttons.values())
    if len(names) != len(set(names)) or len(axes) != len(parsed.axes):
        raise ValueError(f"gamepad mapping ({origin}) uses a control name or code twice")
    return GamepadMapping(parsed.name, axes, buttons)


# -- translation -------------------------------------------------------------


@dataclass(frozen=True)
class RawEvent:
    """The parts of an evdev InputEvent the translation needs."""

    type: int
    code: int
    value: int


def translate(
    raw: Iterable[RawEvent],
    mapping: GamepadMapping,
    abs_range: Callable[[int], tuple[int, int]],
    now: float,
) -> list[GamepadEvent]:
    """Turn raw events into named, normalised events. Unmapped codes are dropped.

    ``abs_range(code)`` gives an axis's (min, max) as reported by the device.
    Key repeats (value 2) are dropped.
    """
    events: list[GamepadEvent] = []
    for e in raw:
        if e.type == EV_ABS and e.code in mapping.axes:
            control, invert = mapping.axes[e.code]
            lo, hi = abs_range(e.code)
            half = (hi - lo) / 2 or 1
            value = max(-1.0, min(1.0, (e.value - (lo + half)) / half))
            events.append(GamepadEvent(control, -value if invert else value, now))
        elif e.type == EV_KEY and e.code in mapping.buttons and e.value in (0, 1):
            events.append(GamepadEvent(mapping.buttons[e.code], float(e.value), now))
    return events


# -- the driver --------------------------------------------------------------


class Evdev:
    """A gamepad through /dev/input. Needs Linux and the 'pi' extra (python-evdev).

    ``device`` is a path like /dev/input/event3; without it, the first device
    whose name contains the mapping's ``name`` and has its buttons is used.
    The gamepad may connect or disconnect at any time.
    """

    fake: ClassVar[type] = FakeGamepad

    def __init__(self, mapping: str = "ps3", device: str | None = None) -> None:
        self.mapping = load_mapping(mapping)  # a file read, not hardware: fails at load time
        self.device = device
        self._dev: Any = None
        self._ranges: dict[int, tuple[int, int]] = {}

    def start(self) -> None:
        try:
            self._open()
        except GamepadDisconnected as e:
            log.warning("%s; waiting for it to connect", e)

    def read(self, timeout: float) -> list[GamepadEvent]:
        dev = self._dev if self._dev is not None else self._open()
        try:
            ready, _, _ = select.select([dev.fd], [], [], timeout)
            if not ready:
                return []
            raw = [RawEvent(e.type, e.code, e.value) for e in dev.read()]
        except BlockingIOError:
            return []
        except OSError as e:
            self._close()
            raise GamepadDisconnected(f"gamepad disconnected: {e}") from e
        return translate(raw, self.mapping, self._range, time.monotonic())

    def stop(self) -> None:
        self._close()

    def _range(self, code: int) -> tuple[int, int]:
        return self._ranges.get(code, (-32768, 32767))

    def _open(self) -> Any:
        import evdev  # pyright: ignore[reportMissingImports]

        path = self.device or find_device(self.mapping, _list_devices())
        if path is None:
            raise GamepadDisconnected(f"no gamepad matching '{self.mapping.name}' found")
        try:
            dev = evdev.InputDevice(path)
        except OSError as e:
            raise GamepadDisconnected(f"cannot open {path}: {e}") from e
        self._ranges = {}
        for code in self.mapping.axes:
            try:
                info = dev.absinfo(code)
                self._ranges[code] = (info.min, info.max)
            except OSError:
                pass  # this device lacks the axis; its events never arrive anyway
        self._dev = dev
        log.info("gamepad connected: %s (%s)", dev.name, path)
        return dev

    def _close(self) -> None:
        if self._dev is not None:
            with contextlib.suppress(OSError):
                self._dev.close()
            self._dev = None


@dataclass(frozen=True)
class DeviceInfo:
    path: str
    name: str
    keys: frozenset[int]


def _list_devices() -> list[DeviceInfo]:
    import evdev  # pyright: ignore[reportMissingImports]

    devices = []
    for path in evdev.list_devices():
        try:
            dev = evdev.InputDevice(path)
        except OSError:
            continue
        keys = frozenset(dev.capabilities().get(EV_KEY, []))
        devices.append(DeviceInfo(path, dev.name, keys))
        dev.close()
    return devices


def find_device(mapping: GamepadMapping, devices: Iterable[DeviceInfo]) -> str | None:
    """The first device named like the mapping that has its buttons.

    Requiring the buttons skips companion devices with similar names, such as
    the PS3 controller's separate "Motion Sensors" device.
    """
    for d in devices:
        if mapping.name in d.name and d.keys & set(mapping.buttons):
            return d.path
    return None
