"""Read the small YAML subset a decision record uses for its front matter."""

from __future__ import annotations

import re
from typing import Final, NamedTuple

__all__ = ["FrontMatter", "parse_front_matter"]

KEY: Final = re.compile(r"([A-Za-z_][\w-]*)\s*:(.*)")
FENCE: Final = "---"


class FrontMatter(NamedTuple):
    """Scalar keys, the ``paths:`` list and every list-valued key of one record."""

    fields: dict[str, str]
    paths: tuple[str, ...]
    duplicates: tuple[str, ...]
    lists: dict[str, tuple[str, ...]]


def _uncomment(value: str) -> str:
    """Drop an unquoted `` #`` tail, as YAML does."""
    head, _, _ = (" " + value).partition(" #")
    return head.strip()


def _scalar(value: str) -> str:
    """Strip quotes, or an unquoted trailing comment."""
    value = value.strip()
    if value[:1] in {"'", '"'}:
        end = value.find(value[0], 1)
        if end > 0:
            return value[1:end]
    return _uncomment(value)


def _inline_list(value: str) -> list[str]:
    value = value.strip()
    if value.startswith("[") and "]" in value:
        inner = value[1 : value.rindex("]")]
    else:
        inner = _uncomment(value)
    return [item for part in inner.split(",") if (item := _scalar(part))]


def _front_lines(text: str) -> list[str] | None:
    """Return the lines between the leading ``---`` fences, or ``None`` if unclosed."""
    lines = text.removeprefix("\ufeff").splitlines()
    if not lines or lines[0].strip() != FENCE:
        return None
    for end, line in enumerate(lines[1:], start=1):
        if line.strip() == FENCE:
            return [entry.strip() for entry in lines[1:end]]
    return None


def parse_front_matter(text: str) -> FrontMatter | None:
    """Read ``key: value`` lines and list keys from the leading block.

    A list is ``- item`` lines under an empty key or ``[a, b]``; it lands in
    ``lists``. Keys other than ``paths`` are also kept as scalars; lines that are
    neither are skipped. Returns ``None`` without a closed block.
    """
    lines = _front_lines(text)
    if lines is None:
        return None
    fields: dict[str, str] = {}
    lists: dict[str, list[str]] = {}
    seen: set[str] = set()
    repeated: list[str] = []
    open_key = ""
    for line in lines:
        if open_key and line.startswith("- "):
            lists.setdefault(open_key, []).append(_scalar(line[2:]))
            continue
        found = KEY.fullmatch(line)
        if found is None:
            continue
        key, value = found.group(1), found.group(2).strip()
        if key in seen:
            repeated.append(key)
        seen.add(key)
        open_key = "" if _uncomment(value) else key
        if key != "paths":
            fields[key] = _scalar(value)
        if key == "paths" or value.startswith("["):
            lists.setdefault(key, []).extend(_inline_list(value))
    frozen = {key: tuple(items) for key, items in lists.items()}
    return FrontMatter(fields, frozen.get("paths", ()), tuple(repeated), frozen)
