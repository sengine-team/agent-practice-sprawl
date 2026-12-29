"""Read baseline JSON, refusing any entry of the wrong shape."""

from __future__ import annotations

import datetime
import json
import re
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline.model import (
    BOUNDARY_RULE,
    Baseline,
    BaselineError,
    Entry,
    Seen,
)
from agent_practice_sprawl.jsonshape import is_object

if TYPE_CHECKING:
    from collections.abc import Mapping
VERSION: Final = 1
ISO_DATE: Final = re.compile(r"\d{4}-\d{2}-\d{2}")
BOUNDARY_KEYS: Final = frozenset({"boundary-edges", "boundary-edges-full"})


def _optional_str(raw: dict[str, object], key: str, where: str) -> str | None:
    value = raw.get(key)
    if value is not None and not isinstance(value, str):
        raise BaselineError(f"{where}: {key} must be a string")
    return value


def _iso_date(value: str, where: str, label: str) -> str:
    try:  # fromisoformat alone also takes forms such as 20261123
        datetime.date.fromisoformat(value if ISO_DATE.fullmatch(value) else "")
    except ValueError as error:
        raise BaselineError(f"{where}: {label} {value!r} is not YYYY-MM-DD") from error
    return value


def _entry(raw: object, where: str) -> Entry:
    if not is_object(raw):
        raise BaselineError(f"{where}: entry must be an object")
    value = raw.get("value")
    if isinstance(value, bool) or not isinstance(value, int):
        raise BaselineError(f"{where}: value must be an integer")
    expires = _optional_str(raw, "expires", where)
    if expires is not None:
        expires = _iso_date(expires, where, "expires")
    return Entry(
        value=value,
        reason=_optional_str(raw, "reason", where),
        accepted=_optional_str(raw, "accepted", where),
        expires=expires,
    )


def _seen(raw: object, where: str) -> Seen:
    if not is_object(raw):
        raise BaselineError(f"{where}: first_seen entry must be an object")
    date, value = raw.get("date"), raw.get("value")
    if (
        not isinstance(date, str)
        or isinstance(value, bool)
        or not isinstance(value, int)
    ):
        raise BaselineError(
            f"{where}: first_seen needs a date string and an integer value"
        )
    return Seen(date=_iso_date(date, where, "first_seen date"), value=value)


def _first_seen(raw: object) -> dict[str, dict[str, Seen]]:
    if not is_object(raw):
        raise BaselineError("baseline: first_seen must be an object")
    result: dict[str, dict[str, Seen]] = {}
    for section, ids in raw.items():
        if not is_object(ids):
            raise BaselineError(f"baseline first_seen {section} must be an object")
        result[section] = {
            ident: _seen(entry, f"{section}/{ident}") for ident, entry in ids.items()
        }
    return result


def _rule(data: Mapping[str, object], key: str, missing: int = 0) -> int:
    rule = data.get(key, missing)
    if isinstance(rule, bool) or not isinstance(rule, int) or rule < 0:
        raise BaselineError(f"baseline: {key} must be a non-negative integer")
    return rule


def parse_baseline(text: str) -> Baseline:
    """Parse baseline JSON text. Raises ``BaselineError`` on a bad shape."""
    try:
        data: object = json.loads(text)
    except json.JSONDecodeError as error:
        raise BaselineError(f"baseline is not valid JSON: {error}") from error
    if not is_object(data) or data.get("version") != VERSION:
        raise BaselineError(f"baseline must be an object with version {VERSION}")
    graph_rule = _rule(data, "graph_rule")
    raw_sections = data.get("sections")
    if not is_object(raw_sections):
        raise BaselineError("baseline: sections must be an object")
    sections: dict[str, dict[str, Entry]] = {}
    for name, ids in raw_sections.items():
        if not is_object(ids):
            raise BaselineError(f"baseline section {name} must be an object")
        sections[name] = {
            ident: _entry(raw, f"{name}/{ident}") for ident, raw in ids.items()
        }
    # Without the section the rule is moot, so it is not written either.
    missing = 0 if BOUNDARY_KEYS & set(sections) else BOUNDARY_RULE
    return Baseline(
        sections=sections,
        graph_rule=graph_rule,
        boundary_rule=_rule(data, "boundary_rule", missing),
        first_seen=_first_seen(data.get("first_seen", {})),
        identity_origin=_optional_str(data, "identity_origin", "baseline"),
    )
