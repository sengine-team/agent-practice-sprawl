"""Joins accepted decision records to the files, sections and rules they name.

Section ``adr-trace`` ratchets problems keyed ``<record>::<problem>``. The
``adr-unenforced-edit`` findings come from the current diff and are never
stored, like the diff size. Callers parse the records and pass them in, so
this module reads no front matter itself.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.adrtrace_ids import is_manual, resolves
from agent_practice_sprawl.files import matches

if TYPE_CHECKING:
    import datetime
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.adrtrace_ids import IdIndex

__all__ = [
    "EDITS_KEY",
    "EDIT_KIND",
    "NOTE_KEY",
    "SECTION",
    "TraceRecord",
    "governing_note",
    "trace_counts",
    "unenforced_edits",
]

SECTION: Final = "adr-trace"
EDIT_KIND: Final = "adr-unenforced-edit"
EDITS_KEY: Final = "adr_unenforced_edits"
NOTE_KEY: Final = "adr_trace_note"
ID_SEP: Final = "::"


class TraceRecord(NamedTuple):
    """One accepted record: its path, date and the two trace lists."""

    path: str
    date: datetime.date | None
    applies_to: tuple[str, ...]
    enforced_by: tuple[str, ...]


def _exempt(record: TraceRecord, since: datetime.date | None) -> bool:
    return since is not None and record.date is not None and record.date < since


def trace_counts(
    root: Path,
    records: Sequence[TraceRecord],
    index: IdIndex,
    since: datetime.date | None,
) -> dict[str, int]:
    """Each ``adr-trace`` problem, valued 1."""
    problems: list[str] = []
    for record in records:
        found: list[str] = []
        if not _exempt(record, since):
            found += ["no applies_to"] if not record.applies_to else []
            found += ["no enforced_by"] if not record.enforced_by else []
        found += [
            f"stale glob {glob}"
            for glob in record.applies_to
            if not any(matches(path, [glob]) for path in index.files)
        ]
        found += [
            f"unknown {ident}"
            for ident in record.enforced_by
            if not resolves(ident, root, index)
        ]
        problems += [f"{record.path}{ID_SEP}{problem}" for problem in found]
    return dict.fromkeys(sorted(problems), 1)


def _governing(records: Sequence[TraceRecord], path: str) -> list[TraceRecord]:
    return [r for r in records if r.applies_to and matches(path, r.applies_to)]


def unenforced_edits(
    records: Sequence[TraceRecord], changed: Sequence[str]
) -> dict[str, str]:
    """``<record>::<file>`` to its detail, for governed files no check holds."""
    found: dict[str, str] = {}
    for path in sorted(set(changed)):
        for record in _governing(records, path):
            if all(is_manual(ident) for ident in record.enforced_by):
                found[f"{record.path}{ID_SEP}{path}"] = (
                    f"{path} is governed by {record.path}, which no check holds; "
                    "add an enforced_by id or update the record"
                )
    return found


def governing_note(
    records: Sequence[TraceRecord], changed: Sequence[str]
) -> str | None:
    """One line naming the records that govern each changed file, else ``None``."""
    parts = [
        f"{path} <- {', '.join(r.path for r in governing)}"
        for path in sorted(set(changed))
        if (governing := _governing(records, path))
    ]
    return (
        f"adr-trace: decisions govern changed files: {'; '.join(parts)}"
        if parts
        else None
    )
