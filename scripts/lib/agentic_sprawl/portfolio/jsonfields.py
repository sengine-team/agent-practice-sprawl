"""Field reader for parsed JSON, shared by plan 5's portfolio and reuse modules."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping


def str_field(obj: Mapping[str, object], key: str) -> str:
    """``obj[key]`` when it is a string, else an empty string."""
    value = obj.get(key)
    return value if isinstance(value, str) else ""
