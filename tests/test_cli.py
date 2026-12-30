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
