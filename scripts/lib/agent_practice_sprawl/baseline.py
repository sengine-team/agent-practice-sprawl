"""Read and write ``.agent-practice-sprawl/baseline.json``, the sectioned ratchet."""

from __future__ import annotations

import datetime
import json
import os
import re
import stat
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.names import STATE

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Set

BASELINE_NAME: Final = "baseline.json"
BASELINE_PATH: Final = Path(STATE) / BASELINE_NAME
ID_SEP: Final = "::"
"""Separates the path or module from the name in ``path::name`` identities."""

type Counts = dict[str, dict[str, int]]
"""Section name -> identity -> value, as sources measure them."""
VERSION: Final = 1
FILE_MODE: Final = 0o644
ISO_DATE: Final = re.compile(r"\d{4}-\d{2}-\d{2}")
_JSON_SPACE: Final = re.compile(r"[ \t\r\n]*")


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


BOUNDARY_RULE: Final = 1
"""Raised when a stored boundary section needs a one-time re-seed."""
_BOUNDARY_KEYS: Final = frozenset({"boundary-edges", "boundary-edges-full"})


@dataclass
class Baseline:
    """Section name -> identity -> entry. Edges always have the value 1.

    ``graph_rule`` is the ``graph.GRAPH_RULE`` the graph-derived sections
    were last seeded with; 0 means a baseline written before it was recorded.

    ``boundary_rule`` is the ``BOUNDARY_RULE`` the ``boundary-edges`` and
    ``boundary-edges-full`` sections were last judged under. A file without
    it reads as 0: written before charterless runs stopped storing those
    sections empty. It is written and read only with one of them.

    ``first_seen`` is section -> identity -> ``Seen`` for the things a source
    watches before it judges them, such as a v2 pair, which is judged once it
    is 30 days old. ``seeding.record_first_seen`` keeps it in step with each
    measurement; ``improve`` and ``accept`` copy it, and ``follow_moves``
    renames its paths. It is written to JSON only when not empty.
    """

    sections: dict[str, dict[str, Entry]]
    graph_rule: int = 0
    boundary_rule: int = BOUNDARY_RULE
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
    missing = 0 if _BOUNDARY_KEYS & set(sections) else BOUNDARY_RULE
    return Baseline(
        sections=sections,
        graph_rule=graph_rule,
        boundary_rule=_rule(data, "boundary_rule", missing),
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
    if b.boundary_rule and _BOUNDARY_KEYS & set(b.sections):
        data["boundary_rule"] = b.boundary_rule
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


def save_baseline(root: Path, b: Baseline) -> None:
    """Write the baseline atomically with mode 0644, creating ``.agent-practice-sprawl/``."""
    path = root / BASELINE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    write_baseline_bytes(
        path, baseline_text(b).replace("\n", os.linesep).encode("utf-8")
    )


@contextmanager
def _baseline_write_lock(directory: Path) -> Generator[None]:
    """Serialize Sprawl writers on POSIX without leaving a lock file behind."""
    if os.name != "posix":
        yield
        return
    import fcntl

    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def write_baseline_bytes(
    path: Path,
    content: bytes,
    *,
    expected: bytes | None = None,
    validate: Callable[[], None] | None = None,
) -> None:
    """Replace the baseline atomically, checking for edits since it was read."""
    with _baseline_write_lock(path.parent):
        if validate is not None:
            validate()
        fd, name = tempfile.mkstemp(dir=path.parent, prefix=".baseline-", suffix=".tmp")
        tmp = Path(name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
            mode = FILE_MODE
            if expected is not None:
                current = path.lstat()
                if not stat.S_ISREG(current.st_mode) or path.read_bytes() != expected:
                    raise BaselineError(
                        "baseline changed during prune; retry the preview"
                    )
                mode = stat.S_IMODE(current.st_mode)
            tmp.chmod(mode)
            tmp.replace(path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
