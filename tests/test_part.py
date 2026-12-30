import re
from dataclasses import dataclass

import pytest

from zonkey.core import Actuator, Command, Part, PartDefinitionError, describe
from zonkey.core.part import Port


@dataclass(frozen=True)
class Out:
    a: int
    b: Command


class Good(Part):
    def step(self, x: int, y: float = 1.5) -> Out:
        return Out(x, Command())


def test_describe_reads_ports_from_step() -> None:
    spec = describe(Good)
    assert spec.inputs == {"x": Port("x", int), "y": Port("y", float, 1.5)}
    assert not spec.inputs["x"].has_default
    assert spec.inputs["y"].has_default
    assert spec.outputs == {"a": Port("a", int), "b": Port("b", Command)}
    assert spec.output_type is Out


def test_optional_return_means_nothing_new() -> None:
    class Sometimes(Part):
        def step(self) -> Out | None:
            return None

    assert describe(Sometimes).output_type is Out


def test_sink_has_no_outputs() -> None:
    class Sink(Part):
        def step(self, x: int) -> None:
            pass

    spec = describe(Sink)
    assert spec.outputs == {}
    assert spec.output_type is None


class NoAnnotation(Part):
    def step(self, x) -> None:  # type: ignore[no-untyped-def]
        pass


class NoReturn(Part):
    def step(self, x: int):  # type: ignore[no-untyped-def]
        pass


class VarArgs(Part):
    def step(self, *xs: int) -> None:
        pass


class ReturnsInt(Part):
    def step(self) -> int:
        return 1


@dataclass
class Mutable:
    a: int


class ReturnsMutable(Part):
    def step(self) -> Mutable:
        return Mutable(1)


class Abstract(Actuator):
    def step(self) -> None:
        pass


class NotAPart:
    def step(self) -> None:
        pass


@pytest.mark.parametrize(
    ("cls", "message"),
    [
        (NoAnnotation, "input 'x' has no type annotation"),
        (NoReturn, "missing return annotation"),
        (VarArgs, "*args and **kwargs aren't allowed"),
        (ReturnsInt, "must return None or a frozen dataclass"),
        (ReturnsMutable, "isn't frozen"),
        (Abstract, "is abstract (doesn't implement: safe_state)"),
        (NotAPart, "is not a subclass of zonkey.core.Part"),
    ],
)
def test_bad_parts_are_rejected(cls: type, message: str) -> None:
    with pytest.raises(PartDefinitionError, match=re.escape(message)):
        describe(cls)
