"""Time spent in each part's step (docs/design.md §6)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class PartStats:
    calls: int
    skipped: int  # ticks where an input had no value yet and no default
    mean_ms: float
    max_ms: float
    p50_ms: float
    p90_ms: float
    p99_ms: float


class Profiler:
    def __init__(self, names: Iterable[str]) -> None:
        self._times: dict[str, list[float]] = {n: [] for n in names}
        self._skipped: dict[str, int] = dict.fromkeys(self._times, 0)

    def record(self, name: str, seconds: float) -> None:
        self._times[name].append(seconds)

    def skip(self, name: str) -> None:
        self._skipped[name] += 1

    def stats(self) -> dict[str, PartStats]:
        out: dict[str, PartStats] = {}
        for name, times in self._times.items():
            if times:
                ms = np.asarray(times) * 1000
                p50, p90, p99 = np.percentile(ms, [50, 90, 99])
                out[name] = PartStats(
                    len(times),
                    self._skipped[name],
                    float(ms.mean()),
                    float(ms.max()),
                    float(p50),
                    float(p90),
                    float(p99),
                )
            else:
                out[name] = PartStats(0, self._skipped[name], 0.0, 0.0, 0.0, 0.0, 0.0)
        return out


def format_stats(stats: Mapping[str, PartStats]) -> str:
    header = ("part", "calls", "skipped", "mean", "p50", "p90", "p99", "max")
    rows = [header] + [
        (
            name,
            str(s.calls),
            str(s.skipped),
            *(f"{v:.2f}" for v in (s.mean_ms, s.p50_ms, s.p90_ms, s.p99_ms, s.max_ms)),
        )
        for name, s in stats.items()
    ]
    widths = [max(len(r[c]) for r in rows) for c in range(len(header))]
    lines = [
        "  ".join(
            cell.ljust(w) if c == 0 else cell.rjust(w)
            for c, (cell, w) in enumerate(zip(r, widths, strict=True))
        )
        for r in rows
    ]
    return "times in ms\n" + "\n".join(lines)
