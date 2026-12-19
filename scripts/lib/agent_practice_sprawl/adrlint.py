"""Lint decision records under ``docs/adr/`` and turn problems into findings.

Which files count: every ``*.md`` directly inside ``docs/adr/`` whose name starts
with a digit. A name that starts with a letter, such as ``README.md`` or
``template.md``, is not a record and is skipped. A name that starts with a digit
but is not ``NNNN-kebab-title.md`` is flagged, so ``12-use-x.md`` cannot slip by.
"""

from __future__ import annotations

import datetime
import re
from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.adrfront import parse_front_matter
from agent_practice_sprawl.findings import Finding

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config, Rejected

__all__ = ["ADR_DIR", "adr_findings", "lint_adrs"]

ADR_DIR: Final = "docs/adr"
STATUSES: Final = ("proposed", "accepted", "superseded", "rejected")
NAME: Final = re.compile(r"(\d{4})-[a-z0-9]+(?:-[a-z0-9]+)*\.md")
NUMBER: Final = re.compile(r"\d{4}")
DATE: Final = re.compile(r"\d{4}-\d{2}-\d{2}")
ENFORCED_ID: Final = re.compile(r"(?:section|rule|test|manual):.+|lint:[^:]+:.+")


class Problem(NamedTuple):
    path: str
    detail: str


class Record(NamedTuple):
    """One parsed record: its file name, scalar keys and the ``paths:`` list."""

    path: str
    number: str
    fields: dict[str, str]
    paths: tuple[str, ...]
    duplicates: tuple[str, ...]
    lists: dict[str, tuple[str, ...]]


def _rejected_problems(record: Record, entries: Sequence[Rejected]) -> list[str]:
    """Check a rejected record's ``paths:`` against the ``[[rejected]]`` entries."""
    paths = frozenset(record.paths)
    name = record.fields.get("rejected", "")
    if name:
        entry = next((e for e in entries if e.name == name), None)
        if entry is None:
            return [
                f"rejected: {name} names no [[rejected]] entry in agent-practice-sprawl.toml"
            ]
        if not paths <= set(entry.paths):
            return [
                f"paths are not all listed by [[rejected]] {name} in agent-practice-sprawl.toml"
            ]
        return []
    if paths and not any(paths <= set(e.paths) for e in entries):
        return [
            f"rejected paths {list(record.paths)} are not within any [[rejected]] "
            "entry in agent-practice-sprawl.toml; add the paths to an entry or name one with "
            "`rejected: <name>`"
        ]
    return []


def _record_problems(
    record: Record, numbers: set[str], entries: Sequence[Rejected]
) -> list[str]:
    problems = [f'duplicate key "{key}"' for key in record.duplicates]
    status = record.fields.get("status", "")
    if status not in STATUSES:
        problems.append(
            f"status must be one of {', '.join(STATUSES)}, found {status or 'none'!r}"
        )
    date = record.fields.get("date", "")
    if not _valid_date(date):
        problems.append(f"date must be YYYY-MM-DD, found {date or 'none'!r}")
    if status == "superseded":
        problems += _superseded_problems(record, numbers)
    if status == "rejected":
        problems += _rejected_problems(record, entries)
    problems += [
        f"enforced_by id {ident!r} must be section:, rule:, test:, "
        "lint:<tool>:<code> or manual: with a value"
        for ident in record.lists.get("enforced_by", ())
        if not ENFORCED_ID.fullmatch(ident)
    ]
    return problems


def _valid_date(value: str) -> bool:
    if not DATE.fullmatch(value):
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _superseded_problems(record: Record, numbers: set[str]) -> list[str]:
    target = record.fields.get("superseded_by", "")
    if not NUMBER.fullmatch(target):
        return [f"superseded needs superseded_by: NNNN, found {target or 'none'!r}"]
    if target == record.number:
        return ["superseded_by names the record itself"]
    if target not in numbers:
        return [f"superseded_by {target} names no record in {ADR_DIR}"]
    return []


def _duplicate_problems(by_number: dict[str, list[str]]) -> list[Problem]:
    used = {int(n) for n in by_number}
    free = max(used, default=0)
    problems: list[Problem] = []
    for number, names in sorted(by_number.items()):
        if len(names) < 2:
            continue
        for name in names[1:]:
            free += 1
            problems.append(
                Problem(
                    f"{ADR_DIR}/{name}",
                    f"number {number} is also used by {names[0]}; renumber one "
                    f"(next free number is {free:04d})",
                )
            )
    return problems


def _problems(root: Path, cfg: Config) -> list[Problem]:
    folder = root / ADR_DIR
    if not folder.is_dir():
        return []
    problems: list[Problem] = []
    by_number: dict[str, list[str]] = {}
    parsed: list[Record] = []
    for file in sorted(folder.glob("*.md")):
        name = file.name
        if not file.is_file() or not name[0].isdigit():
            continue
        path = f"{ADR_DIR}/{name}"
        found = NAME.fullmatch(name)
        if found is None:
            problems.append(Problem(path, "name must be NNNN-kebab-title.md"))
            continue
        by_number.setdefault(found.group(1), []).append(name)
        try:
            text = file.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(Problem(path, "record is not readable: not valid UTF-8"))
            continue
        except OSError as error:
            problems.append(Problem(path, f"record is not readable: {error.strerror}"))
            continue
        front = parse_front_matter(text)
        if front is None:
            problems.append(Problem(path, "missing front matter between --- lines"))
            continue
        parsed.append(Record(path, found.group(1), *front))
    numbers = set(by_number)
    for record in parsed:
        problems += [
            Problem(record.path, p)
            for p in _record_problems(record, numbers, cfg.rejected)
        ]
    return sorted([*problems, *_duplicate_problems(by_number)], key=lambda p: p.path)


def lint_adrs(root: Path, cfg: Config) -> list[str]:
    """Return one ``<record>: <problem>`` line per problem; empty without ``docs/adr/``.

    A rejected record that lists ``paths:`` is within a ``[[rejected]]`` entry when
    its globs are a subset of that entry's. ``rejected: <name>`` picks the entry.
    """
    return [f"{p.path}: {p.detail}" for p in _problems(root, cfg)]


def adr_findings(root: Path, cfg: Config) -> list[Finding]:
    """Each problem as an ``adr`` fail finding named by its record."""
    return [Finding("adr", p.path, p.detail, "fail") for p in _problems(root, cfg)]
