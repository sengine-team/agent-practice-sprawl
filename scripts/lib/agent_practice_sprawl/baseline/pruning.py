"""Remove rows from the baseline text and leave every other byte as it was."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline.model import BaselineError
from agent_practice_sprawl.baseline.parsing import parse_baseline
from agent_practice_sprawl.jsonshape import is_object

if TYPE_CHECKING:
    from collections.abc import Mapping, Set
_JSON_SPACE: Final = re.compile(r"[ \t\r\n]*")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise BaselineError("cannot prune a baseline with duplicate JSON keys")
    return result


def _skip_space(text: str, start: int) -> int:
    return next(_JSON_SPACE.finditer(text, start)).end()


def _member_spans(text: str, start: int) -> dict[str, tuple[int, int, int]]:
    """Locate each member's start, value start and end in a validated object."""
    decoder = json.JSONDecoder()
    spans: dict[str, tuple[int, int, int]] = {}
    pos = start + 1
    while text[key_start := _skip_space(text, pos)] != "}":
        key, key_end = decoder.raw_decode(text, key_start)
        value_start = _skip_space(text, _skip_space(text, key_end) + 1)
        _, end = decoder.raw_decode(text, value_start)
        spans[str(key)] = (pos, value_start, end)
        pos = _skip_space(text, end)
        if text[pos] == "}":
            break
        pos += 1
    return spans


def prune_edge_rows(original: str, live: Mapping[str, int]) -> tuple[str, list[str]]:
    """Remove edges absent from the measured graph."""
    held = parse_baseline(original).sections.get("edges", {})
    return prune_rows(original, {"edges": held.keys() - live.keys()})


def prune_rows(original: str, stale: Mapping[str, Set[str]]) -> tuple[str, list[str]]:
    """Return a byte-preserving splice and the source text of each removed row."""
    decoder = json.JSONDecoder(object_pairs_hook=_unique_object)
    raw: object = decoder.decode(original)
    if not is_object(raw) or not is_object(sections := raw.get("sections")):
        raise BaselineError("baseline: sections must be an object")
    root = _member_spans(original, _skip_space(original, 0))
    section_spans = _member_spans(original, root["sections"][1])
    if any(ids and section not in sections for section, ids in stale.items()):
        raise BaselineError("cannot prune rows from a missing section")
    parts: list[str] = []
    removed: list[str] = []
    cursor = 0
    for section, (_, start, stop) in section_spans.items():
        if not (ids := stale.get(section)):
            continue
        rows = sections[section]
        if not is_object(rows) or ids - rows.keys():
            raise BaselineError(f"cannot prune missing rows from {section}")
        parts.append(original[cursor : start + 1])
        parts.append(_splice_rows(original, start, stop, ids, removed))
        cursor = stop
        for ident in ids:
            del rows[ident]
    candidate = "".join([*parts, original[cursor:]])
    if decoder.decode(candidate) != raw:
        raise BaselineError("prune would change data outside stale rows")
    return candidate, removed


def _splice_rows(
    original: str, start: int, stop: int, stale: Set[str], removed: list[str]
) -> str:
    spans = _member_spans(original, start)
    kept: list[str] = []
    for key, (member_start, _, end) in spans.items():
        row = original[member_start:end]
        if key in stale:
            removed.append(row[_skip_space(row, 0) :])
        else:
            kept.append(row)
    tail = original[max(end for _, _, end in spans.values()) : stop]
    return ",".join(kept) + tail
