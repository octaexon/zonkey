"""Value types shared by parts, and the type-compatibility rules used by the wiring check."""

from __future__ import annotations

import types as _types
from dataclasses import dataclass
from typing import Any, Generic, Literal, TypeVar, Union, get_args, get_origin

import numpy as np

T = TypeVar("T")

_NONE = type(None)


@dataclass(frozen=True, eq=False)
class Frame:
    """A camera image and the time it was captured."""

    t: float
    image: np.ndarray
    colorspace: str = "RGB"


@dataclass(frozen=True)
class Command:
    """Steering and throttle, each normalised to [-1, 1].

    steering: -1 is full left, 1 is full right.
    throttle: -1 is full reverse, 1 is full forward.
    """

    steering: float = 0.0
    throttle: float = 0.0


Mode = Literal["user", "pilot_steer", "pilot", "stopped"]


@dataclass(frozen=True)
class Stale(Generic[T]):
    """Passed instead of a value that is older than the input's ``max_age_ms``.

    ``value`` is the last value seen, or None if there has never been one.
    A port only receives Stale if its annotation includes it, for example
    ``user: Command | Stale[Command]``.
    """

    value: T | None
    age_s: float


def union_members(t: Any) -> tuple[Any, ...]:
    """The members of a union type, flattened; a non-union type is its own only member."""
    origin = get_origin(t)
    if origin is Union or origin is _types.UnionType:
        members: list[Any] = []
        for arg in get_args(t):
            members.extend(union_members(arg))
        return tuple(members)
    return (t,)


def is_stale_type(t: Any) -> bool:
    return t is Stale or get_origin(t) is Stale


def accepts_stale(t: Any) -> bool:
    """Whether a port annotated with ``t`` can receive a Stale marker."""
    return any(is_stale_type(m) for m in union_members(t))


def compatible(produced: Any, accepted: Any) -> bool:
    """Whether values of type ``produced`` may flow into a port annotated ``accepted``.

    None is never stored in a channel (a part returns None for "nothing new"),
    so it is ignored on the producing side. Stale members of the accepting
    annotation are ignored too: they say how staleness is reported, not what
    values are accepted.
    """
    if produced is Any or accepted is Any:
        return True
    acc = [m for m in union_members(accepted) if not is_stale_type(m)]
    if any(m is Any for m in acc):
        return True
    prod = [m for m in union_members(produced) if m is not _NONE]
    if not prod:
        return False
    return all(any(_member_compatible(p, a) for a in acc) for p in prod)


# Numeric widening, as in Python's typing rules: an int is acceptable where a float is.
_WIDENS_TO: dict[Any, tuple[type, ...]] = {float: (int,), complex: (int, float)}


def _member_compatible(p: Any, a: Any) -> bool:
    if p == a:
        return True
    p_origin, a_origin = get_origin(p), get_origin(a)

    if p_origin is Literal:
        values = get_args(p)
        if a_origin is Literal:
            return set(values) <= set(get_args(a))
        return all(_member_compatible(type(v), a) for v in values)
    if a_origin is Literal:
        return False

    p_cls, a_cls = p_origin or p, a_origin or a
    if not (isinstance(p_cls, type) and isinstance(a_cls, type)):
        return False
    if any(issubclass(p_cls, w) for w in _WIDENS_TO.get(a, ())):
        return True
    try:
        if not issubclass(p_cls, a_cls):
            return False
    except TypeError:  # for example a Protocol that isn't runtime-checkable
        return False

    p_args, a_args = get_args(p), get_args(a)
    if not a_args:
        return True  # an unparameterised port (list) accepts any parameterisation (list[int])
    if not p_args or len(p_args) != len(a_args):
        return False
    return all(compatible(x, y) for x, y in zip(p_args, a_args, strict=True))


def type_name(t: Any) -> str:
    """A short, readable name for a type annotation, for error messages."""
    if t is _NONE:
        return "None"
    if isinstance(t, type) and not get_args(t):
        return t.__qualname__
    return repr(t).replace("typing.", "").replace("zonkey.core.types.", "")
