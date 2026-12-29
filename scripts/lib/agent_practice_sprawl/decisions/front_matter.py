"""Read the small YAML subset a decision record uses for its front matter."""

from __future__ import annotations

import re
from typing import Final, NamedTuple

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


def _entries(lines: list[str]) -> list[tuple[str, str, list[str]]]:
    """Each key with its value and the ``- item`` lines under it when it is empty."""
    entries: list[tuple[str, str, list[str]]] = []
    for line in lines:
        if found := KEY.fullmatch(line):
            entries.append((found.group(1), found.group(2).strip(), []))
        elif line.startswith("- ") and entries and not _uncomment(entries[-1][1]):
            entries[-1][2].append(_scalar(line[2:]))
    return entries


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
    lists: dict[str, tuple[str, ...]] = {}
    seen: set[str] = set()
    repeated: list[str] = []
    for key, value, items in _entries(lines):
        if key in seen:
            repeated.append(key)
        seen.add(key)
        if key != "paths":
            fields[key] = _scalar(value)
        is_list = key == "paths" or value.startswith("[")
        if is_list or items:
            inline = _inline_list(value) if is_list else []
            lists[key] = (*lists.get(key, ()), *inline, *items)
    return FrontMatter(fields, lists.get("paths", ()), tuple(repeated), lists)
