"""The ``zonkey`` command (docs/design.md §13).

Commands are added as their milestones land. No command is registered before
it does something.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import click

from zonkey import __version__
from zonkey.config import Car, load_car
from zonkey.config.loader import calibration_path_for
from zonkey.core import ConfigError, ZonkeyError
from zonkey.core.graph import wiring_table

LOG_LEVELS = ["debug", "info", "warning", "error"]

car_argument = click.argument("car", type=click.Path(exists=True, dir_okay=False, path_type=Path))
calibration_option = click.option(
    "--calibration",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Calibration overlay. Default: CAR's .calibration.yml next to it, if present.",
)
no_calibration_option = click.option(
    "--no-calibration", is_flag=True, help="Ignore any calibration overlay."
)
fake_hardware_option = click.option(
    "--fake-hardware", is_flag=True, help="Replace every hardware driver with its fake."
)


@click.group()
@click.version_option(__version__, prog_name="zonkey")
@click.option(
    "--log-level",
    type=click.Choice(LOG_LEVELS, case_sensitive=False),
    default="warning",
    show_default=True,
)
def main(log_level: str) -> None:
    """Drive, record and train a small autonomous car."""
    logging.basicConfig(
        level=log_level.upper(), format="%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    )


def _load(
    car: Path, calibration: Path | None, no_calibration: bool, fake_hardware: bool = False
) -> Car:
    """Load a car or exit with every problem listed."""
    if calibration and no_calibration:
        raise click.UsageError("--calibration and --no-calibration can't be used together")
    try:
        return load_car(
            car,
            calibration=None if no_calibration else (calibration or "auto"),
            fake_hardware=fake_hardware,
        )
    except ConfigError as e:
        for problem in e.problems:
            click.secho(f"error: {problem}", fg="red", err=True)
        n = len(e.problems)
        click.echo(f"{car}: {n} problem{'s' if n != 1 else ''}", err=True)
        raise SystemExit(1) from None


@main.command()
@car_argument
@calibration_option
@no_calibration_option
def check(car: Path, calibration: Path | None, no_calibration: bool) -> None:
    """Check a car file: its format, arguments and wiring.

    Builds the hardware drivers and parts without starting them, so it's safe
    to run on a laptop.
    """
    loaded = _load(car, calibration, no_calibration)
    hw = len(loaded.hardware)
    click.echo(
        f"{car}: {len(loaded.parts)} parts, {hw} hardware driver{'s' if hw != 1 else ''}, "
        f"loop {loaded.loop.rate_hz:g} Hz"
        + (f", calibration {loaded.calibration}" if loaded.calibration else "")
    )
    click.echo(wiring_table(loaded.parts))
    for w in loaded.warnings:
        click.secho(f"warning: {w}", fg="yellow")
    click.echo("ok")


@main.command()
@car_argument
@calibration_option
@no_calibration_option
@fake_hardware_option
@click.option("--max-ticks", type=click.IntRange(min=0), help="Stop after this many ticks.")
def drive(
    car: Path,
    calibration: Path | None,
    no_calibration: bool,
    fake_hardware: bool,
    max_ticks: int | None,
) -> None:
    """Drive the car. Ctrl-C stops it (the motor goes to neutral)."""
    loaded = _load(car, calibration, no_calibration, fake_hardware)  # the vehicle logs warnings
    click.echo(
        f"driving {car} at {loaded.loop.rate_hz:g} Hz"
        + (" with fake hardware" if fake_hardware else "")
        + "; Ctrl-C to stop"
    )
    try:
        report = loaded.run(max_ticks=max_ticks)
    except ZonkeyError as e:
        click.secho(f"error: {e}", fg="red", err=True)
        if e.__cause__ is not None:
            click.secho(f"  caused by: {e.__cause__!r}", fg="red", err=True)
        raise SystemExit(1) from None
    click.echo(report.format())


@main.command()
@car_argument
@fake_hardware_option
@click.option(
    "--part",
    "part_names",
    multiple=True,
    help="Calibrate only this part (repeatable). Default: every servo and ESC.",
)
def calibrate(car: Path, fake_hardware: bool, part_names: tuple[str, ...]) -> None:
    """Find the pulse widths for the car's servos and ESCs, interactively.

    Starts only the PWM drivers those parts use. The values found are saved to
    CAR's calibration overlay (CAR.calibration.yml next to it).
    """
    from zonkey.calibrate import Aborted, Calibratable, calibrate_parts, write_calibration

    loaded = _load(car, None, False, fake_hardware)
    targets = [
        (wp.name, wp.part)
        for wp in loaded.parts
        if isinstance(wp.part, Calibratable) and (not part_names or wp.name in part_names)
    ]
    found = {name for name, _ in targets}
    missing = [n for n in part_names if n not in found]
    if missing:
        raise click.UsageError(f"no servo or ESC part named: {', '.join(missing)}")
    if not targets:
        raise click.UsageError("this car has no servo or ESC parts to calibrate")

    drivers: list[object] = []
    for _, part in targets:
        if not any(part.pwm is d for d in drivers):
            drivers.append(part.pwm)
    try:
        for d in drivers:
            start = getattr(d, "start", None)
            if callable(start):
                start()
        updates = calibrate_parts(targets, click.getchar, click.echo)
    except Aborted:
        click.echo("quit: nothing saved")
        raise SystemExit(1) from None
    finally:
        for d in reversed(drivers):
            stop = getattr(d, "stop", None)
            if callable(stop):
                stop()

    path = loaded.calibration or calibration_path_for(car)
    if updates:
        write_calibration(path, updates)
        click.echo(f"saved to {path}:")
        for name, values in updates.items():
            click.echo(f"  {name}: " + ", ".join(f"{k}={v}" for k, v in values.items()))
    else:
        click.echo("nothing changed")


@main.command()
@click.option("--mapping", default="ps3", show_default=True, help="Built-in name or YAML file.")
@click.option("--device", help="Input device, e.g. /dev/input/event3. Default: found by name.")
def gamepad(mapping: str, device: str | None) -> None:
    """Print gamepad events by control name, to check pairing and the mapping.

    Needs Linux and the 'pi' extra. Ctrl-C to stop.
    """
    from zonkey.hw import evdev_gamepad
    from zonkey.hw.interfaces import GamepadDisconnected

    try:
        source = evdev_gamepad.Evdev(mapping=mapping, device=device)
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    click.echo(f"mapping '{mapping}': {', '.join(source.mapping.controls)}")
    click.echo("move sticks and press buttons; Ctrl-C to stop")
    waiting = False
    try:
        while True:
            try:
                events = source.read(timeout=0.5)
            except ModuleNotFoundError:
                raise click.ClickException(
                    "python-evdev isn't installed: this needs Linux and `uv sync --extra pi`"
                ) from None
            except GamepadDisconnected as e:
                if not waiting:
                    click.echo(f"waiting: {e}")
                    waiting = True
                time.sleep(1)
                continue
            if waiting:
                click.echo("connected")
                waiting = False
            for event in events:
                click.echo(f"{event.control:<12} {event.value:+.2f}")
    except KeyboardInterrupt:
        pass
    finally:
        source.stop()
