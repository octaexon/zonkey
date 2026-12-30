"""The part interface (docs/design.md §4).

A part's inputs are the keyword parameters of its ``step`` method; its outputs
are the fields of the frozen dataclass ``step`` returns. Both are read from the
type annotations when a car is loaded, so mistakes surface before anything runs.
"""

from __future__ import annotations

import abc
import dataclasses
import functools
import inspect
from dataclasses import dataclass
from typing import Any, get_type_hints

from zonkey.core.errors import PartDefinitionError
from zonkey.core.types import _NONE, type_name, union_members

_NO_DEFAULT: Any = inspect.Parameter.empty


class Part(abc.ABC):
    """A unit of vehicle behaviour, called once per tick.

    Subclasses implement ``step`` with annotated keyword parameters (its inputs)
    and an annotated return type: ``None`` for a sink, or a frozen dataclass whose
    fields are its outputs. Returning ``None`` from a part with outputs means
    "nothing new this tick"; a field set to ``None`` means "nothing new for this
    port". Channels keep their previous value and timestamp in both cases.

    Constructors must not touch hardware or start threads: ``zonkey check``
    builds parts without running them. Acquire resources in ``start``.
    """

    def start(self) -> None:  # noqa: B027 - optional hook, deliberately empty
        """Acquire resources. Called once, in car order, before the first tick."""

    @abc.abstractmethod
    def step(self, *args: Any, **kwargs: Any) -> Any:
        """Called once per tick with the part's inputs as keyword arguments."""

    def stop(self) -> None:  # noqa: B027 - optional hook, deliberately empty
        """Release resources. Called once, in reverse car order, however the run ends."""


class Actuator(Part):
    """A part that moves hardware. The vehicle can always force it to a safe state."""

    @abc.abstractmethod
    def safe_state(self) -> None:
        """Set motor to neutral and centre steering.

        Must be idempotent and must not raise. It may be called from the
        watchdog thread while ``step`` is running.
        """


@dataclass(frozen=True)
class Port:
    name: str
    type: Any
    default: Any = _NO_DEFAULT

    @property
    def has_default(self) -> bool:
        return self.default is not _NO_DEFAULT


@dataclass(frozen=True)
class PartSpec:
    """The inputs and outputs of a part class, read from its ``step`` method."""

    inputs: dict[str, Port]
    outputs: dict[str, Port]
    output_type: type | None


@functools.cache
def describe(cls: type) -> PartSpec:
    """Read a part class's ports, or raise PartDefinitionError explaining what's wrong."""
    name = getattr(cls, "__qualname__", repr(cls))
    if not (isinstance(cls, type) and issubclass(cls, Part)):
        raise PartDefinitionError(f"{name} is not a subclass of zonkey.core.Part")
    if inspect.isabstract(cls):
        missing = ", ".join(sorted(getattr(cls, "__abstractmethods__", ())))
        raise PartDefinitionError(f"{name} is abstract (doesn't implement: {missing})")

    step = cls.step
    try:
        hints = get_type_hints(step)
    except Exception as e:
        raise PartDefinitionError(f"{name}.step: cannot resolve type annotations: {e}") from e

    inputs: dict[str, Port] = {}
    params = list(inspect.signature(step).parameters.values())[1:]  # skip self
    for p in params:
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            raise PartDefinitionError(
                f"{name}.step: *args and **kwargs aren't allowed; every input must be named"
            )
        if p.kind is p.POSITIONAL_ONLY:
            raise PartDefinitionError(f"{name}.step: input '{p.name}' can't be positional-only")
        if p.name not in hints:
            raise PartDefinitionError(f"{name}.step: input '{p.name}' has no type annotation")
        inputs[p.name] = Port(p.name, hints[p.name], p.default)

    if "return" not in hints:
        raise PartDefinitionError(
            f"{name}.step: missing return annotation (use '-> None' for a part with no outputs)"
        )
    returned = [m for m in union_members(hints["return"]) if m is not _NONE]
    if not returned:
        return PartSpec(inputs=inputs, outputs={}, output_type=None)
    out = returned[0]
    if len(returned) > 1 or not (isinstance(out, type) and dataclasses.is_dataclass(out)):
        raise PartDefinitionError(
            f"{name}.step must return None or a frozen dataclass "
            f"(optionally '| None'), not {type_name(hints['return'])}"
        )
    if not out.__dataclass_params__.frozen:  # type: ignore[attr-defined]
        raise PartDefinitionError(f"{name}.step returns {out.__qualname__}, which isn't frozen")
    field_hints = get_type_hints(out)
    outputs = {f.name: Port(f.name, field_hints[f.name]) for f in dataclasses.fields(out)}
    return PartSpec(inputs=inputs, outputs=outputs, output_type=out)
