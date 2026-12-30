"""The ``zonkey`` command.

Commands are added as their milestones land (see docs/design.md, §13 and §17).
No command is registered before it does something.
"""

import click

from zonkey import __version__


@click.group()
@click.version_option(__version__, prog_name="zonkey")
def main() -> None:
    """Drive, record and train a small autonomous car."""
