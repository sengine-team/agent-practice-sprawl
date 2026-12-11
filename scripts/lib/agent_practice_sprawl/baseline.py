"""Read and write ``.agent-practice-sprawl/baseline.json``, the sectioned ratchet."""

from __future__ import annotations

import datetime
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.names import STATE

BASELINE_NAME: Final = "baseline.json"
BASELINE_PATH: Final = Path(STATE) / BASELINE_NAME
ID_SEP: Final = "::"
"""Separates the path or module from the name in ``path::name`` identities."""

type Counts = dict[str, dict[str, int]]
"""Section name -> identity -> value, as sources measure them."""
VERSION: Final = 1
FILE_MODE: Final = 0o644
ISO_DATE: Final = re.compile(r"\d{4}-\d{2}-\d{2}")


class BaselineError(ValueError):
    """The baseline file cannot be read or has the wrong shape."""


@dataclass
class Entry:
    value: int
    reason: str | None = None
    accepted: str | None = None
    expires: str | None = None


@dataclass(frozen=True)
class Seen:
    """When an identity was first measured, and the lowest value since.

    ``date`` is ISO ``YYYY-MM-DD``.
    """

    date: str
    value: int


@dataclass
class Baseline:
    """Section name -> identity -> entry. Edges always have the value 1.

    ``graph_rule`` is the ``graph.GRAPH_RULE`` the graph-derived sections
    were last seeded with; 0 means a baseline written before it was recorded.

    ``first_seen`` is section -> identity -> ``Seen`` for the things a source
    watches before it judges them, such as a v2 pair, which is judged once it
    is 30 days old. ``seeding.record_first_seen`` keeps it in step with each
    measurement; ``improve`` and ``accept`` copy it, and ``follow_moves``
    renames its paths. It is written to JSON only when not empty.
    """

    sections: dict[str, dict[str, Entry]]
    graph_rule: int = 0
    first_seen: dict[str, dict[str, Seen]] = field(
        default_factory=dict[str, dict[str, Seen]]
    )
    identity_origin: str | None = None
    """Git snapshot the retained identities refer to, when known."""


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


def parse_baseline(text: str) -> Baseline:
    """Parse baseline JSON text. Raises ``BaselineError`` on a bad shape."""
    try:
        data: object = json.loads(text)
    except json.JSONDecodeError as error:
        raise BaselineError(f"baseline is not valid JSON: {error}") from error
    if not is_object(data) or data.get("version") != VERSION:
        raise BaselineError(f"baseline must be an object with version {VERSION}")
    graph_rule = data.get("graph_rule", 0)
    if (
        isinstance(graph_rule, bool)
        or not isinstance(graph_rule, int)
        or graph_rule < 0
    ):
        raise BaselineError("baseline: graph_rule must be a non-negative integer")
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
    return Baseline(
        sections=sections,
        graph_rule=graph_rule,
        first_seen=_first_seen(data.get("first_seen", {})),
        identity_origin=_optional_str(data, "identity_origin", "baseline"),
    )


def baseline_text(b: Baseline) -> str:
    """Return the sorted JSON text of ``b``, omitting empty optional fields."""
    sections: dict[str, dict[str, dict[str, int | str]]] = {}
    for name, ids in b.sections.items():
        out: dict[str, dict[str, int | str]] = {}
        for ident, entry in ids.items():
            fields: dict[str, int | str] = {"value": entry.value}
            if entry.reason is not None:
                fields["reason"] = entry.reason
            if entry.accepted is not None:
                fields["accepted"] = entry.accepted
            if entry.expires is not None:
                fields["expires"] = entry.expires
            out[ident] = fields
        sections[name] = out
    data: dict[str, object] = {
        "version": VERSION,
        "graph_rule": b.graph_rule,
        "sections": sections,
    }
    seen = {
        section: {i: {"date": s.date, "value": s.value} for i, s in ids.items()}
        for section, ids in b.first_seen.items()
        if ids
    }
    if seen:
        data["first_seen"] = seen
    if b.identity_origin is not None:
        data["identity_origin"] = b.identity_origin
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def load_baseline(root: Path) -> Baseline:
    """Read the baseline under ``root``. A missing file is empty."""
    path = root / BASELINE_PATH
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Baseline(sections={})
    except (OSError, UnicodeDecodeError) as error:
        raise BaselineError(f"cannot read {path}: {error}") from error
    return parse_baseline(text)


def save_baseline(root: Path, b: Baseline) -> None:
    """Write the baseline atomically with mode 0644, creating ``.agent-practice-sprawl/``."""
    path = root / BASELINE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".baseline-", suffix=".tmp")
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(baseline_text(b))
        tmp.chmod(FILE_MODE)  # mkstemp creates 0600; other uids must read it
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
