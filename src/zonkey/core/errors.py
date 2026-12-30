"""Exceptions raised by zonkey."""


class ZonkeyError(Exception):
    """Base class for zonkey's own errors."""


class ProblemsError(ZonkeyError):
    """An error that carries a list of problems, all reported at once."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = list(problems)
        super().__init__("\n".join(self.problems))


class PartDefinitionError(ZonkeyError):
    """A part class doesn't follow the part interface (see docs/design.md §4)."""


class WiringError(ProblemsError):
    """Parts are connected incorrectly (see docs/design.md §5.3)."""


class ConfigError(ProblemsError):
    """A car file or calibration file is invalid."""


class PartError(ZonkeyError):
    """A part failed while the vehicle was running."""


class WatchdogTripped(ZonkeyError):
    """A tick took longer than the watchdog allows; actuators were made safe."""
