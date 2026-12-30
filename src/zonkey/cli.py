"""The ``zonkey`` command (docs/design.md §13).

Commands are added as their milestones land. No command is registered before
it does something.
"""

from __future__ import annotations

import logging
from pathlib import Path

import click

from zonkey import __version__
from zonkey.config import load_car
from zonkey.core import ConfigError
from zonkey.core.graph import wiring_table

LOG_LEVELS = ["debug", "info", "warning", "error"]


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


@main.command()
@click.argument("car", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--calibration",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Calibration overlay. Default: CAR's .calibration.yml next to it, if present.",
)
@click.option("--no-calibration", is_flag=True, help="Ignore any calibration overlay.")
def check(car: Path, calibration: Path | None, no_calibration: bool) -> None:
    """Check a car file: its format, arguments and wiring.

    Builds the hardware drivers and parts without starting them, so it's safe
    to run on a laptop.
    """
    if calibration and no_calibration:
        raise click.UsageError("--calibration and --no-calibration can't be used together")
    try:
        loaded = load_car(car, calibration=None if no_calibration else (calibration or "auto"))
    except ConfigError as e:
        for problem in e.problems:
            click.secho(f"error: {problem}", fg="red", err=True)
        n = len(e.problems)
        click.echo(f"{car}: {n} problem{'s' if n != 1 else ''}", err=True)
        raise SystemExit(1) from None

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
