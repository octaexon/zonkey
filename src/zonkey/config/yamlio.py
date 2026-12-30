"""Safe YAML loading that remembers line numbers, so errors can point at the file."""

from __future__ import annotations

from collections.abc import Hashable
from pathlib import Path
from typing import Any

import yaml
from yaml.constructor import ConstructorError
from yaml.nodes import MappingNode, SequenceNode
from yaml.resolver import BaseResolver


class LineDict(dict[Any, Any]):
    """A YAML mapping, with the line it starts on and the line of each key."""

    line: int = 0
    key_lines: dict[Any, int]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.key_lines = {}


class LineList(list[Any]):
    """A YAML sequence, with the line it starts on."""

    line: int = 0


class _Loader(yaml.SafeLoader):
    """SafeLoader (no Python-specific tags) that builds LineDict and LineList."""


def _construct_mapping(loader: _Loader, node: MappingNode) -> LineDict:
    loader.flatten_mapping(node)
    mapping = LineDict()
    mapping.line = node.start_mark.line + 1
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)  # type: ignore[arg-type]
        if not isinstance(key, Hashable):
            raise ConstructorError(None, None, "unhashable key", key_node.start_mark)
        if key in mapping:
            raise ConstructorError(None, None, f"duplicate key '{key}'", key_node.start_mark)
        mapping[key] = loader.construct_object(value_node, deep=True)  # type: ignore[arg-type]
        mapping.key_lines[key] = key_node.start_mark.line + 1
    return mapping


def _construct_sequence(loader: _Loader, node: SequenceNode) -> LineList:
    items = LineList(loader.construct_sequence(node, deep=True))
    items.line = node.start_mark.line + 1
    return items


_Loader.add_constructor(BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)  # type: ignore[arg-type]
_Loader.add_constructor(BaseResolver.DEFAULT_SEQUENCE_TAG, _construct_sequence)  # type: ignore[arg-type]


def load_yaml(path: Path) -> Any:
    """Parse a YAML file safely. Raises yaml.YAMLError (with a line) if it's invalid."""
    with path.open(encoding="utf-8") as f:
        return yaml.load(f, Loader=_Loader)


def line_of(data: Any, loc: tuple[int | str, ...]) -> int | None:
    """The line of the deepest node along ``loc`` (a path of keys and indexes)."""
    line: int | None = getattr(data, "line", None)
    node = data
    for key in loc:
        if isinstance(node, LineDict):
            line = node.key_lines.get(key, line)
            if key not in node:
                break
            node = node[key]
        elif isinstance(node, LineList) and isinstance(key, int) and 0 <= key < len(node):
            node = node[key]
            line = getattr(node, "line", line)
        else:
            break
    return line
