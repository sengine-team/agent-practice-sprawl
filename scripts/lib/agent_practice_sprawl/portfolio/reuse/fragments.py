"""Copied fragments, joined when they overlap."""

from __future__ import annotations

import json

from agent_practice_sprawl.jsonshape import is_list, is_object

Fragment = tuple[str, int, int]
"""A farm file path with the first and last line of a copied block."""


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _fragment(entry: object) -> Fragment | None:
    if not is_object(entry):
        return None
    name, start, end = (
        entry.get("name"),
        _int(entry.get("start")),
        _int(entry.get("end")),
    )
    if not isinstance(name, str) or start is None or end is None:
        return None
    return name, start, end


def parse_pairs(text: str) -> list[tuple[Fragment, Fragment]]:
    """Read the clone pairs from a jscpd JSON report; ``ValueError`` if malformed."""
    data: object = json.loads(text)
    duplicates = data.get("duplicates") if is_object(data) else None
    if not is_list(duplicates):
        raise ValueError("report has no duplicates list")
    pairs: list[tuple[Fragment, Fragment]] = []
    for dup in duplicates:
        if not is_object(dup):
            raise ValueError("clone is not an object")
        first, second = (
            _fragment(dup.get("firstFile")),
            _fragment(dup.get("secondFile")),
        )
        if first is None or second is None:
            raise ValueError("clone has no file range")
        pairs.append((first, second))
    return pairs


def _find(parent: dict[Fragment, Fragment], item: Fragment) -> Fragment:
    while parent[item] != item:
        parent[item] = parent[parent[item]]
        item = parent[item]
    return item


def _overlap(a: Fragment, b: Fragment) -> bool:
    return a[0] == b[0] and a[1] <= b[2] and b[1] <= a[2]


def components(pairs: list[tuple[Fragment, Fragment]]) -> list[list[Fragment]]:
    """Join pairs that share a fragment, or fragments that overlap in one file."""
    parent: dict[Fragment, Fragment] = {}
    for first, second in pairs:
        parent.setdefault(first, first)
        parent.setdefault(second, second)
        parent[_find(parent, first)] = _find(parent, second)
    ordered = sorted(parent)
    for index, item in enumerate(ordered):
        for other in ordered[index + 1 :]:
            if other[0] != item[0]:
                break
            if _overlap(item, other):
                parent[_find(parent, item)] = _find(parent, other)
    groups: dict[Fragment, list[Fragment]] = {}
    for item in ordered:
        groups.setdefault(_find(parent, item), []).append(item)
    return list(groups.values())


def _merge_by_file(fragments: list[Fragment]) -> list[Fragment]:
    spans: dict[str, tuple[int, int]] = {}
    for name, start, end in fragments:
        low, high = spans.get(name, (start, end))
        spans[name] = (min(low, start), max(high, end))
    return [(name, low, high) for name, (low, high) in sorted(spans.items())]


def members_of(
    fragments: list[Fragment], index: dict[str, tuple[str, str]]
) -> tuple[tuple[str, str, int, int], ...]:
    return tuple(
        (*index[name], start, end)
        for name, start, end in _merge_by_file(fragments)
        if name in index
    )
