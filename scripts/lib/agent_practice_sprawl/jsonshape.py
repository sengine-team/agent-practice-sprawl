"""Type guards and a file reader for JSON, shared by every module that reads a tool's output."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, TypeGuard

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    """True when ``value`` is a JSON object."""
    return isinstance(value, dict)


def is_list(value: object) -> TypeGuard[list[object]]:
    """True when ``value`` is a JSON array."""
    return isinstance(value, list)


def is_map(value: object) -> TypeGuard[dict[object, object]]:
    """True when ``value`` is a mapping whose keys are not known to be strings."""
    return isinstance(value, dict)


def strings(value: object) -> list[str]:
    """The strings in a list, or none when ``value`` is no list."""
    if not is_list(value):
        return []
    return [item for item in value if isinstance(item, str)]


def str_field(obj: Mapping[str, object], key: str) -> str:
    """``obj[key]`` when it is a string, else an empty string."""
    value = obj.get(key)
    return value if isinstance(value, str) else ""


def parse_object(text: str) -> dict[str, object] | None:
    """The JSON object ``text`` spells, or ``None`` when it spells none."""
    try:
        data: object = json.loads(text)
    except ValueError:
        return None
    return data if is_object(data) else None


def read_object(path: Path) -> dict[str, object] | None:
    """The JSON object in ``path``, or ``None`` when it holds none or cannot be read."""
    try:
        return parse_object(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None
