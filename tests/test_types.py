from typing import Any, Literal

import numpy as np
import pytest

from zonkey.core.types import Command, Frame, Mode, Stale, accepts_stale, compatible, type_name


@pytest.mark.parametrize(
    ("produced", "accepted"),
    [
        (int, int),
        (int, float),  # numeric widening
        (bool, float),
        (float, complex),
        (int, object),
        (Command, Command),
        (Frame, Frame),
        (np.ndarray, np.ndarray),
        (int, int | None),
        (int | None, int),  # None is never stored, so it's ignored when produced
        (int, int | Stale[int]),
        (Literal["user"], Mode),
        (Mode, str),
        (list[int], list),
        (list[int], list[int]),
        (list[int], list[float]),
        (tuple[int, int], tuple[int, int]),
        (Any, int),
        (int, Any),
    ],
)
def test_compatible(produced: Any, accepted: Any) -> None:
    assert compatible(produced, accepted)


@pytest.mark.parametrize(
    ("produced", "accepted"),
    [
        (float, int),
        (str, int),
        (Command, Frame),
        (int | str, int),
        (str, Mode),
        (Literal["user", "boss"], Mode),
        (list, list[int]),
        (list[str], list[int]),
        (tuple[int], tuple[int, int]),
        (None, int),
    ],
)
def test_incompatible(produced: Any, accepted: Any) -> None:
    assert not compatible(produced, accepted)


def test_accepts_stale() -> None:
    assert accepts_stale(Stale)
    assert accepts_stale(Stale[int])
    assert accepts_stale(int | Stale[int])
    assert not accepts_stale(int)


def test_type_names() -> None:
    assert type_name(int) == "int"
    assert type_name(Command) == "Command"
    assert type_name(int | None) == "int | None"
    assert type_name(type(None)) == "None"
