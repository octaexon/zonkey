from pathlib import Path

from click.testing import CliRunner

from zonkey import __version__
from zonkey.cli import main


def test_help_lists_usage() -> None:
    result = CliRunner().invoke(main, ["--help"])
    assert result.exit_code == 0
    assert "Usage: main" in result.output or "Usage: zonkey" in result.output


def test_version() -> None:
    result = CliRunner().invoke(main, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


CAR = """\
parts:
  - { name: count, type: "fakes:Counter" }
  - { name: double, type: "fakes:Doubler", inputs: { x: n } }
"""


def test_check_prints_the_wiring(tmp_path: Path) -> None:
    car = tmp_path / "car.yml"
    car.write_text(CAR)
    result = CliRunner().invoke(main, ["check", str(car)])
    assert result.exit_code == 0, result.output
    assert "2 parts, 0 hardware drivers, loop 20 Hz" in result.output
    assert "x ← n" in result.output
    assert "warning:" in result.output  # channel 'y' is never read
    assert result.output.rstrip().endswith("ok")


def test_check_reports_problems_and_fails(tmp_path: Path) -> None:
    car = tmp_path / "car.yml"
    car.write_text(CAR.replace("x: n", "x: m") + '  - { name: bad, type: "fakes:Nope" }\n')
    result = CliRunner().invoke(main, ["check", str(car)])
    assert result.exit_code == 1
    assert f"{car}:4: part 'bad'" in result.output
    # Wiring is only checked once every part builds, so 'x: m' isn't reported yet:
    # checking a partial car would report errors about the missing part instead.
    assert "1 problem" in result.output

    car.write_text(CAR.replace("x: n", "x: m"))
    result = CliRunner().invoke(main, ["check", str(car)])
    assert result.exit_code == 1
    assert "reads channel 'm', which no part writes" in result.output


EXAMPLE = Path(__file__).parent.parent / "cars" / "example.yml"


def copy_example(tmp_path: Path) -> Path:
    car = tmp_path / "example.yml"
    car.write_text(EXAMPLE.read_text())
    (tmp_path / "example.calibration.yml").write_text(
        EXAMPLE.with_name("example.calibration.yml").read_text()
    )
    return car


def test_drive_with_fake_hardware() -> None:
    result = CliRunner().invoke(
        main, ["drive", str(EXAMPLE), "--fake-hardware", "--max-ticks", "5"]
    )
    assert result.exit_code == 0, result.output
    assert "with fake hardware" in result.output
    assert "ran 5 ticks" in result.output


def test_calibrate_saves_changed_values(tmp_path: Path) -> None:
    car = copy_example(tmp_path)
    # steering: centre +10, keep left, keep right; throttle: accept all three
    presses = ".\rss\r\r\r"
    result = CliRunner().invoke(main, ["calibrate", str(car), "--fake-hardware"], input=presses)
    assert result.exit_code == 0, result.output
    assert "saved to" in result.output
    import yaml

    saved = yaml.safe_load((tmp_path / "example.calibration.yml").read_text())
    assert saved["steering"]["center_us"] == 1465
    assert saved["steering"]["left_us"] == 1709  # kept from the file
    assert saved["throttle"]["max_forward"] == 0.48


def test_calibrate_one_part_and_quit(tmp_path: Path) -> None:
    car = copy_example(tmp_path)
    before = (tmp_path / "example.calibration.yml").read_text()
    result = CliRunner().invoke(
        main, ["calibrate", str(car), "--fake-hardware", "--part", "throttle"], input="]q"
    )
    assert result.exit_code == 1
    assert "nothing saved" in result.output
    assert "steering" not in result.output.split("keys:")[1]
    assert (tmp_path / "example.calibration.yml").read_text() == before

    result = CliRunner().invoke(main, ["calibrate", str(car), "--part", "wheel"])
    assert result.exit_code == 2
    assert "no servo or ESC part named: wheel" in result.output


def test_gamepad_prints_named_events(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from zonkey.hw import evdev_gamepad
    from zonkey.hw.interfaces import GamepadDisconnected, GamepadEvent

    class Scripted(evdev_gamepad.Evdev):
        def __init__(self, mapping: str = "ps3", device: str | None = None) -> None:
            super().__init__(mapping, device)
            self.calls = 0

        def read(self, timeout: float) -> list[GamepadEvent]:
            self.calls += 1
            if self.calls == 1:
                raise GamepadDisconnected("no gamepad matching 'PLAYSTATION(R)3' found")
            if self.calls == 2:
                return [GamepadEvent("cross", 1.0, 0.0), GamepadEvent("left_x", -0.5, 0.0)]
            raise KeyboardInterrupt

    monkeypatch.setattr(evdev_gamepad, "Evdev", Scripted)
    monkeypatch.setattr("time.sleep", lambda s: None)
    result = CliRunner().invoke(main, ["gamepad"])
    assert result.exit_code == 0, result.output
    assert "waiting: no gamepad matching" in result.output
    assert "connected" in result.output
    assert "cross        +1.00" in result.output
    assert "left_x       -0.50" in result.output
