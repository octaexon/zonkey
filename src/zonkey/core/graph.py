"""Wiring parts together, and checking the wiring before anything runs (docs/design.md §5)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from zonkey.core.errors import WiringError
from zonkey.core.part import Part, PartSpec, describe
from zonkey.core.types import accepts_stale, compatible, type_name

PREV = "prev:"


@dataclass(frozen=True)
class Binding:
    """Where an input port reads from. ``channel`` None means unconnected: the port's default."""

    channel: str | None
    prev: bool = False  # read the value as it was at the end of the previous tick
    max_age_s: float | None = None  # older values arrive as Stale


@dataclass(frozen=True)
class WiredPart:
    name: str
    part: Part
    spec: PartSpec
    inputs: Mapping[str, Binding]  # port -> binding
    outputs: Mapping[str, str]  # port -> channel
    where: str = ""  # for messages, e.g. "cars/example.yml:12"

    @property
    def label(self) -> str:
        return f"{self.where}: part '{self.name}'" if self.where else f"part '{self.name}'"


def wire(
    name: str,
    part: Part,
    *,
    inputs: Mapping[str, str | None] | None = None,
    outputs: Mapping[str, str] | None = None,
    max_age_ms: Mapping[str, float] | None = None,
    where: str = "",
) -> WiredPart:
    """Connect a part's ports to channels. Unlisted ports use a channel with the port's name.

    An input mapped to None is unconnected: it always gets the parameter's default
    (or ``Stale(None, inf)`` if it accepts Stale), so the part must provide one.

    Raises WiringError for unknown ports and invalid bindings. Use ``check`` on
    the whole car to validate how parts connect to each other.
    """
    inputs, outputs, max_age_ms = dict(inputs or {}), dict(outputs or {}), dict(max_age_ms or {})
    spec = describe(type(part))
    label = f"{where}: part '{name}'" if where else f"part '{name}'"
    problems: list[str] = []

    def unknown(kind: str, ports: Mapping[str, object], known: Mapping[str, object]) -> None:
        for port in ports:
            if port not in known:
                choices = ", ".join(known) or "none"
                problems.append(f"{label}: unknown {kind} port '{port}' (ports: {choices})")

    unknown("input", inputs, spec.inputs)
    unknown("output", outputs, spec.outputs)
    unknown("input", max_age_ms, spec.inputs)

    in_bindings: dict[str, Binding] = {}
    for port, p in spec.inputs.items():
        target = inputs.get(port, port)
        if target is None:
            if not p.has_default and not accepts_stale(p.type):
                problems.append(
                    f"{label}: input '{port}' is unconnected, so it needs a default value"
                )
            if port in max_age_ms:
                problems.append(f"{label}: input '{port}' is unconnected; max_age_ms has no effect")
            in_bindings[port] = Binding(None)
            continue
        prev = target.startswith(PREV)
        channel = target.removeprefix(PREV)
        if not channel:
            problems.append(f"{label}: input '{port}' has an empty channel name")
        age = max_age_ms.get(port)
        if age is not None:
            if age <= 0:
                problems.append(f"{label}: max_age_ms for '{port}' must be positive")
            if not accepts_stale(p.type):
                problems.append(
                    f"{label}: input '{port}' has max_age_ms, but its annotation "
                    f"({type_name(p.type)}) doesn't accept Stale; "
                    f"annotate it as '{type_name(p.type)} | Stale[...]'"
                )
        in_bindings[port] = Binding(channel, prev, None if age is None else age / 1000)

    out_bindings: dict[str, str] = {}
    for port in spec.outputs:
        channel = outputs.get(port, port)
        if channel.startswith(PREV) or not channel:
            problems.append(f"{label}: output '{port}' has an invalid channel name '{channel}'")
        out_bindings[port] = channel

    if problems:
        raise WiringError(problems)
    return WiredPart(name, part, spec, in_bindings, out_bindings, where)


def check(parts: Sequence[WiredPart]) -> list[str]:
    """Check how parts connect. Raises WiringError listing every problem; returns warnings.

    Errors: duplicate part names; a channel written by more than one part; an
    input whose channel nobody writes, or is written only by a later part (use
    ``prev:`` for that); a ``prev:`` input without a first-tick value; and
    mismatched types. Warning: a channel that is written but never read.
    """
    problems: list[str] = []
    warnings: list[str] = []

    seen: set[str] = set()
    for wp in parts:
        if wp.name in seen:
            problems.append(f"{wp.label}: duplicate part name")
        seen.add(wp.name)

    writers: dict[str, list[tuple[int, WiredPart, str]]] = {}
    for i, wp in enumerate(parts):
        for port, channel in wp.outputs.items():
            writers.setdefault(channel, []).append((i, wp, port))
    for channel, ws in writers.items():
        if len(ws) > 1:
            names = ", ".join(f"'{w.name}.{port}'" for _, w, port in ws)
            problems.append(
                f"{ws[1][1].label}: channel '{channel}' is written by more than one part ({names})"
            )

    read: set[str] = set()
    for i, wp in enumerate(parts):
        for port, binding in wp.inputs.items():
            channel = binding.channel
            if channel is None:
                continue  # unconnected: checked in wire()
            read.add(channel)
            p = wp.spec.inputs[port]
            ws = writers.get(channel)
            if not ws:
                problems.append(
                    f"{wp.label}: input '{port}' reads channel '{channel}', which no part writes"
                )
                continue
            j, producer, out_port = ws[0]
            if not binding.prev and j >= i:
                who = "itself" if producer is wp else f"'{producer.name}', which runs later"
                problems.append(
                    f"{wp.label}: input '{port}' reads channel '{channel}', written by {who}; "
                    f"move the writer earlier, or read 'prev:{channel}'"
                )
            if binding.prev and not p.has_default and not accepts_stale(p.type):
                problems.append(
                    f"{wp.label}: input '{port}' reads 'prev:{channel}', which has no value on "
                    f"the first tick; give the parameter a default value"
                )
            produced = producer.spec.outputs[out_port].type
            if not compatible(produced, p.type):
                problems.append(
                    f"{wp.label}: input '{port}' expects {type_name(p.type)}, but channel "
                    f"'{channel}' carries {type_name(produced)} (from '{producer.name}.{out_port}')"
                )

    for channel, ws in writers.items():
        if channel not in read:
            for _, wp, port in ws:
                warnings.append(
                    f"{wp.label}: output '{port}' writes channel '{channel}', which no part reads"
                )

    if problems:
        raise WiringError(problems)
    return warnings


def wiring_table(parts: Sequence[WiredPart]) -> str:
    """The wiring as a plain-text table, in run order."""
    rows = [("#", "part", "type", "inputs", "outputs")]
    for i, wp in enumerate(parts, 1):
        ins = [
            f"{port} ← (unconnected)"
            if b.channel is None
            else f"{port} ← {'prev:' if b.prev else ''}{b.channel}"
            + (f" (max {b.max_age_s * 1000:g} ms)" if b.max_age_s is not None else "")
            for port, b in wp.inputs.items()
        ]
        outs = [f"{port} → {ch}" for port, ch in wp.outputs.items()]
        kind = type(wp.part).__qualname__
        n = max(len(ins), len(outs), 1)
        ins += [""] * (n - len(ins))
        outs += [""] * (n - len(outs))
        for k in range(n):
            first = k == 0
            rows.append(
                (
                    str(i) if first else "",
                    wp.name if first else "",
                    kind if first else "",
                    ins[k] or ("-" if first else ""),
                    outs[k] or ("-" if first else ""),
                )
            )
    widths = [max(len(r[c]) for r in rows) for c in range(5)]
    lines = [
        "  ".join(cell.ljust(w) for cell, w in zip(r, widths, strict=True)).rstrip() for r in rows
    ]
    return "\n".join(lines)
