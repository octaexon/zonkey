"""Channels: named slots holding the latest value and when it was written (docs/design.md §5.1)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Sample:
    value: Any
    t: float


class Channels:
    def __init__(self) -> None:
        self._samples: dict[str, Sample] = {}

    def write(self, name: str, value: Any, t: float) -> None:
        self._samples[name] = Sample(value, t)

    def read(self, name: str) -> Sample | None:
        return self._samples.get(name)

    def snapshot(self, names: Iterable[str]) -> dict[str, Sample]:
        return {n: s for n in names if (s := self._samples.get(n)) is not None}

    def __contains__(self, name: object) -> bool:
        return name in self._samples
