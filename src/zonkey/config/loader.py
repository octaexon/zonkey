"""Loading a car file and its calibration overlay (docs/design.md §10).

Every problem found is collected and reported together, each with the file and
line it comes from. Loading builds hardware drivers and parts but never starts
them, so it is safe to do without the car's hardware attached.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, get_origin, get_type_hints

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model

from zonkey.config.registry import resolve
from zonkey.config.yamlio import LineDict, line_of, load_yaml
from zonkey.core.clock import Clock
from zonkey.core.errors import ConfigError, PartDefinitionError, WiringError
from zonkey.core.graph import WiredPart, check, wire
from zonkey.core.part import Part, describe
from zonkey.core.types import compatible, type_name, union_members
from zonkey.core.vehicle import RunReport, Vehicle

# -- the file format ---------------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoopConfig(_Strict):
    rate_hz: float = Field(default=20.0, gt=0)
    watchdog_ms: float | None = Field(default=250.0, gt=0)  # null turns the watchdog off


class HardwareEntry(_Strict):
    type: str
    args: dict[str, Any] = Field(default_factory=dict)


class PartEntry(_Strict):
    name: str = Field(min_length=1)
    type: str
    args: dict[str, Any] = Field(default_factory=dict)
    inputs: dict[str, str | None] = Field(default_factory=dict)  # null: unconnected
    outputs: dict[str, str] = Field(default_factory=dict)
    max_age_ms: dict[str, float] = Field(default_factory=dict)


class CarFile(_Strict):
    loop: LoopConfig = Field(default_factory=LoopConfig)
    hardware: dict[str, HardwareEntry] = Field(default_factory=dict)
    parts: list[PartEntry] = Field(min_length=1)


# -- the loaded car ----------------------------------------------------------


@dataclass
class Car:
    path: Path
    calibration: Path | None
    loop: LoopConfig
    hardware: dict[str, object]
    parts: list[WiredPart]
    warnings: list[str] = field(default_factory=list)
    fake_hardware: bool = False

    def vehicle(self, clock: Clock | None = None) -> Vehicle:
        watchdog_s = None if self.loop.watchdog_ms is None else self.loop.watchdog_ms / 1000
        return Vehicle(self.parts, hardware=self.hardware, clock=clock, watchdog_s=watchdog_s)

    def run(self, clock: Clock | None = None, max_ticks: int | None = None) -> RunReport:
        return self.vehicle(clock).run(self.loop.rate_hz, max_ticks=max_ticks)


Calibration = Path | str | None | Literal["auto"]


def calibration_path_for(car: Path) -> Path:
    """The default calibration overlay for a car: cars/x.yml → cars/x.calibration.yml."""
    return car.with_name(f"{car.stem}.calibration.yml")


def load_car(
    path: Path | str, calibration: Calibration = "auto", fake_hardware: bool = False
) -> Car:
    """Load and check a car. Raises ConfigError listing every problem.

    ``calibration``: "auto" uses the default overlay if it exists; None uses none.
    ``fake_hardware``: replace every hardware driver with its fake (after checking
    the driver's own arguments), so the car runs without its hardware.
    """
    path = Path(path)
    problems: list[str] = []
    raw = _read(path)
    if not isinstance(raw, LineDict):
        raise ConfigError([f"{path}:1: a car file must be a mapping with a 'parts' list"])

    cal_path: Path | None
    if calibration == "auto":
        cal_path = calibration_path_for(path)
        cal_path = cal_path if cal_path.exists() else None
    else:
        cal_path = None if calibration is None else Path(calibration)
    overridden: dict[tuple[str, str], str] = {}  # (entry name, arg) -> "file:line"
    if cal_path is not None:
        _apply_calibration(raw, cal_path, problems, overridden)

    try:
        car = CarFile.model_validate(raw)
    except ValidationError as e:
        for err in e.errors():
            loc = tuple(err["loc"])
            where = f"{path}:{line_of(raw, loc)}"
            problems.append(f"{where}: {_loc_text(loc)}: {err['msg']}")
        raise ConfigError(problems) from None
    for i, entry in enumerate(car.parts):
        if entry.name in car.hardware:
            problems.append(
                f"{path}:{line_of(raw, ('parts', i))}: part '{entry.name}' has the same name as "
                "a hardware entry; names must be unique so calibration files are unambiguous"
            )
    if problems:
        raise ConfigError(problems)

    def arg_where(section: str, key: str | int, name: str) -> Callable[[str], str]:
        def where(arg: str) -> str:
            if (name, arg) in overridden:
                return overridden[(name, arg)]
            return f"{path}:{line_of(raw, (section, key, 'args', arg))}"

        return where

    search = [path.resolve().parent]  # parts may live in a module next to the car file
    hardware: dict[str, object] = {}
    failed_hardware: set[str] = set()
    for name, hw_entry in car.hardware.items():
        hw = _build(
            hw_entry.type,
            hw_entry.args,
            f"{path}:{line_of(raw, ('hardware', name))}",
            f"hardware '{name}'",
            arg_where("hardware", name, name),
            {},
            set(),
            problems,
            search,
            fake=fake_hardware,
        )
        if hw is None:
            failed_hardware.add(name)
        else:
            hardware[name] = hw

    parts: list[WiredPart] = []
    for i, entry in enumerate(car.parts):
        where = f"{path}:{line_of(raw, ('parts', i))}"
        part = _build(
            entry.type,
            entry.args,
            where,
            f"part '{entry.name}'",
            arg_where("parts", i, entry.name),
            hardware,
            failed_hardware,
            problems,
            search,
            must_be_part=True,
        )
        if part is None:
            continue
        try:
            parts.append(
                wire(
                    entry.name,
                    part,
                    inputs=entry.inputs,
                    outputs=entry.outputs,
                    max_age_ms=entry.max_age_ms,
                    where=where,
                )
            )
        except WiringError as e:
            problems.extend(e.problems)

    if problems:
        raise ConfigError(problems)
    try:
        warnings = check(parts)
    except WiringError as e:
        raise ConfigError(e.problems) from None
    return Car(path, cal_path, car.loop, hardware, parts, warnings, fake_hardware)


# -- helpers -----------------------------------------------------------------


def _read(path: Path) -> Any:
    try:
        return load_yaml(path)
    except OSError as e:
        raise ConfigError([f"{path}: cannot read: {e.strerror or e}"]) from None
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        line = f":{mark.line + 1}" if mark is not None else ""
        problem = getattr(e, "problem", None) or str(e)
        raise ConfigError([f"{path}{line}: invalid YAML: {problem}"]) from None


def _loc_text(loc: tuple[Any, ...]) -> str:
    text = ""
    for piece in loc:
        text += f"[{piece}]" if isinstance(piece, int) else (f".{piece}" if text else str(piece))
    return text


def _apply_calibration(
    raw: LineDict, cal_path: Path, problems: list[str], overridden: dict[tuple[str, str], str]
) -> None:
    """Merge a calibration overlay into the car's args. It can't change anything else."""
    cal = _read(cal_path)
    if cal is None:
        return
    if not isinstance(cal, LineDict):
        problems.append(f"{cal_path}:1: a calibration file must map part names to arguments")
        return

    entries: dict[str, dict[str, Any]] = {}
    parts = raw.get("parts")
    if isinstance(parts, list):
        for p in parts:
            if isinstance(p, dict) and isinstance(p.get("name"), str):
                entries[p["name"]] = p
    hw = raw.get("hardware")
    if isinstance(hw, dict):
        for name, h in hw.items():
            if isinstance(h, dict):
                entries.setdefault(name, h)

    for name, values in cal.items():
        line = cal.key_lines.get(name)
        if name not in entries:
            problems.append(f"{cal_path}:{line}: no part or hardware named '{name}' in the car")
            continue
        if not isinstance(values, LineDict):
            problems.append(f"{cal_path}:{line}: '{name}' must map argument names to values")
            continue
        target = entries[name].setdefault("args", LineDict())
        if not isinstance(target, dict):
            continue  # the car file itself is wrong; validation reports it
        for arg, value in values.items():
            target[arg] = value
            overridden[(name, arg)] = f"{cal_path}:{values.key_lines.get(arg)}"


def _build(
    type_name_: str,
    args: dict[str, Any],
    where: str,
    what: str,
    arg_where: Callable[[str], str],
    hardware: dict[str, object],
    failed_hardware: set[str],
    problems: list[str],
    search: list[Path],
    *,
    must_be_part: bool = False,
    fake: bool = False,
) -> Any | None:
    """Resolve a type, check its arguments, and construct it. None if anything failed.

    With ``fake``, a hardware driver is built (to run its own checks) and then
    replaced by its fake, named by the driver's ``fake`` class attribute.
    """
    try:
        cls = resolve(type_name_, search)
    except LookupError as e:
        problems.append(f"{where}: {what}: {e}")
        return None
    if must_be_part:
        try:
            describe(cls)
        except PartDefinitionError as e:
            problems.append(f"{where}: {what}: {e}")
            return None
        if not issubclass(cls, Part):  # describe() checks this; narrows the type
            return None
    elif not callable(cls):
        problems.append(f"{where}: {what}: '{type_name_}' is not a class")
        return None

    kwargs = _check_args(cls, args, where, what, arg_where, hardware, failed_hardware, problems)
    if kwargs is None:
        return None
    try:
        built = cls(**kwargs)
        if fake and not getattr(cls, "is_fake", False):
            fake_cls = getattr(cls, "fake", None)
            if fake_cls is None:
                problems.append(f"{where}: {what}: {cls.__qualname__} has no fake to replace it")
                return None
            return fake_cls.from_args(**kwargs)
        return built
    except Exception as e:
        problems.append(
            f"{where}: {what}: {getattr(cls, '__qualname__', type_name_)}(...) failed: {e}"
        )
        return None


def _check_args(
    cls: Any,
    args: dict[str, Any],
    where: str,
    what: str,
    arg_where: Callable[[str], str],
    hardware: dict[str, object],
    failed_hardware: set[str],
    problems: list[str],
) -> dict[str, Any] | None:
    """Validate args against the constructor's signature and type hints, with pydantic.

    A string naming a hardware entry is replaced by that driver when the parameter
    isn't annotated to accept a plain string.
    """
    name = getattr(cls, "__qualname__", repr(cls))
    try:
        sig = inspect.signature(cls)
    except (TypeError, ValueError):
        return dict(args)  # no signature to check against
    try:
        hints = get_type_hints(cls.__init__)
    except Exception:
        hints = {}

    before = len(problems)
    fields: dict[str, Any] = {}
    resolved: dict[str, Any] = {}
    allow_extra = False
    for pname, p in sig.parameters.items():
        if p.kind is p.VAR_KEYWORD:
            allow_extra = True
            continue
        if p.kind in (p.VAR_POSITIONAL, p.POSITIONAL_ONLY):
            continue
        ann = hints.get(pname, Any)
        value = args.get(pname)
        if isinstance(value, str) and not compatible(str, ann):
            if value in failed_hardware:
                problems.append(
                    f"{arg_where(pname)}: {what}: argument '{pname}' refers to hardware "
                    f"'{value}', which failed to load"
                )
                continue
            if value in hardware:
                driver = hardware[value]
                if not _is_instance(driver, ann):
                    problems.append(
                        f"{arg_where(pname)}: {what}: argument '{pname}' expects "
                        f"{type_name(ann)}, but hardware '{value}' is "
                        f"{type(driver).__qualname__}"
                    )
                resolved[pname] = driver
                continue
        fields[pname] = (ann, ... if p.default is p.empty else p.default)

    model = create_model(  # type: ignore[call-overload]
        f"{name}Args",
        __config__=ConfigDict(
            arbitrary_types_allowed=True,
            extra="allow" if allow_extra else "forbid",
            protected_namespaces=(),
        ),
        **fields,
    )
    try:
        validated = model.model_validate({k: v for k, v in args.items() if k not in resolved})
    except ValidationError as e:
        accepted = (
            ", ".join(
                n
                for n, q in sig.parameters.items()
                if q.kind not in (q.VAR_POSITIONAL, q.VAR_KEYWORD)
            )
            or "none"
        )
        for err in e.errors():
            arg = str(err["loc"][0]) if err["loc"] else "?"
            if err["type"] == "extra_forbidden":
                msg = f"unknown argument '{arg}' for {name} (arguments: {accepted})"
            elif err["type"] == "missing":
                msg = f"missing required argument '{arg}' for {name}"
            else:
                msg = f"argument '{arg}': {err['msg']}"
            problems.append(f"{arg_where(arg) if arg in args else where}: {what}: {msg}")
        return None
    if len(problems) > before:
        return None
    kwargs = {k: getattr(validated, k) for k in fields}
    kwargs.update(validated.model_extra or {})
    kwargs.update(resolved)
    return kwargs


def _is_instance(obj: object, ann: Any) -> bool:
    for member in union_members(ann):
        if member is Any:
            return True
        cls = get_origin(member) or member
        if isinstance(cls, type):
            try:
                if isinstance(obj, cls):
                    return True
            except TypeError:  # a Protocol that isn't runtime-checkable: can't tell
                return True
    return False
