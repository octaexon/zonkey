from pathlib import Path

import pytest

from zonkey.hw.evcodes import ABS, BTN, EV_ABS, EV_KEY
from zonkey.hw.evdev_gamepad import (
    DeviceInfo,
    Evdev,
    RawEvent,
    find_device,
    load_mapping,
    translate,
)


def test_builtin_ps3_mapping() -> None:
    m = load_mapping("ps3")
    assert m.name == "PLAYSTATION(R)3"
    assert m.axes[ABS["ABS_X"]] == ("left_x", False)
    assert m.axes[ABS["ABS_RY"]] == ("right_y", True)
    assert m.buttons[BTN["BTN_SOUTH"]] == "cross"
    assert m.buttons[BTN["BTN_START"]] == "start"
    assert {"left_x", "right_y", "triangle", "cross", "start"} <= set(m.controls)


def test_mapping_errors(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no built-in gamepad mapping 'xbox'"):
        load_mapping("xbox")
    bad = tmp_path / "bad.yml"
    bad.write_text("name: pad\nbuttons: { a: BTN_NOPE }\n")
    with pytest.raises(ValueError, match="unknown button code 'BTN_NOPE'"):
        load_mapping(bad)
    dup = tmp_path / "dup.yml"
    dup.write_text("name: pad\naxes: { x: { code: ABS_X } }\nbuttons: { x: BTN_SOUTH }\n")
    with pytest.raises(ValueError, match="twice"):
        load_mapping(dup)
    with pytest.raises(ValueError, match="cannot read"):
        load_mapping(tmp_path / "missing.yml")


def test_custom_mapping_with_numeric_codes(tmp_path: Path) -> None:
    path = tmp_path / "pad.yml"
    path.write_text("name: My Pad\naxes: { wheel: { code: 0 } }\nbuttons: { go: 304 }\n")
    m = load_mapping(path)
    assert m.axes == {0: ("wheel", False)}
    assert m.buttons == {304: "go"}


def test_translate_normalises_axes_and_buttons() -> None:
    m = load_mapping("ps3")
    ranges = {ABS["ABS_X"]: (0, 255), ABS["ABS_RY"]: (0, 255)}
    raw = [
        RawEvent(EV_ABS, ABS["ABS_X"], 0),  # stick fully left
        RawEvent(EV_ABS, ABS["ABS_X"], 255),  # fully right
        RawEvent(EV_ABS, ABS["ABS_RY"], 0),  # right stick pushed up: inverted to +1
        RawEvent(EV_KEY, BTN["BTN_SOUTH"], 1),
        RawEvent(EV_KEY, BTN["BTN_SOUTH"], 2),  # key repeat: dropped
        RawEvent(EV_KEY, BTN["BTN_SOUTH"], 0),
        RawEvent(EV_KEY, 0x2FF, 1),  # unmapped: dropped
    ]
    events = translate(raw, m, lambda code: ranges[code], now=5.0)
    assert [(e.control, e.value) for e in events] == [
        ("left_x", -1.0),
        ("left_x", 1.0),
        ("right_y", 1.0),
        ("cross", 1.0),
        ("cross", 0.0),
    ]
    assert all(e.t == 5.0 for e in events)


def test_find_device_skips_the_motion_sensors() -> None:
    m = load_mapping("ps3")
    devices = [
        DeviceInfo("/dev/input/event0", "Logitech USB Keyboard", frozenset({30, 31})),
        DeviceInfo(
            "/dev/input/event4", "Sony PLAYSTATION(R)3 Controller Motion Sensors", frozenset()
        ),
        DeviceInfo(
            "/dev/input/event5",
            "Sony PLAYSTATION(R)3 Controller",
            frozenset({BTN["BTN_SOUTH"], BTN["BTN_START"]}),
        ),
    ]
    assert find_device(m, devices) == "/dev/input/event5"
    assert find_device(m, devices[:2]) is None


def test_constructing_the_driver_only_reads_the_mapping() -> None:
    Evdev(mapping="ps3")
    with pytest.raises(ValueError):
        Evdev(mapping="nope")
