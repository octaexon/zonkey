"""Finding part and hardware classes by name (docs/design.md §10.3)."""

from __future__ import annotations

import importlib
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

#: Entry-point group for short names like "parts.Arbiter" or "hw.PCA9685".
#: zonkey registers its own types here, and so can other packages.
GROUP = "zonkey.types"


def short_names() -> list[str]:
    return sorted(ep.name for ep in entry_points(group=GROUP))


@contextmanager
def _searching(folders: Sequence[Path]) -> Iterator[None]:
    added = [str(f) for f in folders if str(f) not in sys.path]
    sys.path[:0] = added
    try:
        yield
    finally:
        for f in added:
            sys.path.remove(f)


def resolve(name: str, search: Sequence[Path] = ()) -> Any:
    """Return the object a type name refers to. Raises LookupError if there's none.

    A name is either a registered short name, or 'package.module:Attribute'.
    Modules are imported from the Python path, or from the ``search`` folders
    (the loader passes the car file's folder, so a car can keep its own parts
    next to it).
    """
    if ":" in name:
        module_name, _, attr = name.partition(":")
        try:
            with _searching(search):
                obj: Any = importlib.import_module(module_name)
        except ImportError as e:
            raise LookupError(f"cannot import module '{module_name}': {e}") from e
        for piece in attr.split("."):
            try:
                obj = getattr(obj, piece)
            except AttributeError:
                raise LookupError(f"module '{module_name}' has no attribute '{attr}'") from None
        return obj

    for ep in entry_points(group=GROUP):
        if ep.name == name:
            try:
                return ep.load()
            except ImportError as e:
                raise LookupError(f"cannot load '{name}' ({ep.value}): {e}") from e
    known = ", ".join(short_names()) or "none installed yet"
    raise LookupError(
        f"unknown type '{name}' (short names: {known}; or give 'package.module:Class')"
    )
