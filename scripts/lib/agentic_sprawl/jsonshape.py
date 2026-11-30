"""Type guards for parsed JSON, shared by every module that reads a tool's output."""

from __future__ import annotations

from typing import TypeGuard


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    """True when ``value`` is a JSON object."""
    return isinstance(value, dict)


def is_list(value: object) -> TypeGuard[list[object]]:
    """True when ``value`` is a JSON array."""
    return isinstance(value, list)


def is_map(value: object) -> TypeGuard[dict[object, object]]:
    """True when ``value`` is a mapping whose keys are not known to be strings."""
    return isinstance(value, dict)
