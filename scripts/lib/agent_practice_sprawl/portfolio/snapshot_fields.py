"""Read the fields of a portfolio snapshot, and how many weeks a finding has lasted."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.portfolio.tools.jsonfields import str_field

if TYPE_CHECKING:
    from collections.abc import Sequence
type Snapshot = dict[str, object]

WEEK_DAYS: Final = 7


def rows_of(snapshot: Snapshot, key: str) -> list[dict[str, object]]:
    value = snapshot.get(key)
    return [item for item in value if is_object(item)] if is_list(value) else []


def number_in(item: dict[str, object], key: str) -> float | None:
    value = item.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def strings_in(item: dict[str, object], key: str) -> list[str]:
    value = item.get(key)
    return [str(v) for v in value] if is_list(value) else []


def objects_in(item: dict[str, object], key: str) -> list[list[object]]:
    value = item.get(key)
    return [row for row in value if is_list(row)] if is_list(value) else []


def snapshot_day(snapshot: Snapshot) -> date | None:
    try:
        return date.fromisoformat(str_field(snapshot, "date"))
    except ValueError:
        return None


def _has(snapshot: Snapshot, key: str, ident: str) -> bool:
    return any(item.get("id") == ident for item in rows_of(snapshot, key))


def _scanned(snapshot: Snapshot, key: str) -> bool:
    """False only when the snapshot says the scan behind ``key`` did not run."""
    scanned = snapshot.get("scanned")
    return not is_object(scanned) or scanned.get(key) is not False


def _monday(day: date) -> date:
    year, week, _ = day.isocalendar()
    return date.fromisocalendar(year, week, 1)


@dataclass(frozen=True)
class Streak:
    held: int
    """ISO weeks in a row that held the item, the current week included."""
    skipped: int
    """ISO weeks inside the run whose scan did not run; they neither count nor break it."""


def streak_weeks(
    earlier: Sequence[Snapshot], key: str, ident: str, today: date | None
) -> Streak:
    """Count the current ISO week, then walk ``earlier`` snapshots newest first.

    The current run holds the item, so its week is week 1. Earlier snapshots
    in the current week, or in a week already seen, are ignored: the newest
    snapshot of a week decides it. The walk starts from the current week's
    Monday, so the week right before it must be present. A week whose
    snapshot says the ``key`` scan did not run is skipped: it neither counts
    nor breaks. The walk stops at a snapshot without a date, a scanned week
    without ``ident``, or a missing ISO week. Without ``today`` only the
    current week counts.
    """
    if today is None:
        return Streak(1, 0)
    held, skipped = 1, 0
    newer = _monday(today)
    for snapshot in earlier:
        day = snapshot_day(snapshot)
        if day is None:
            break
        monday = _monday(day)
        if monday >= newer:
            continue
        if (newer - monday).days != WEEK_DAYS:
            break
        newer = monday
        if not _scanned(snapshot, key):
            skipped += 1
        elif _has(snapshot, key, ident):
            held += 1
        else:
            break
    return Streak(held, skipped)


def streak(snapshots: list[dict[str, object]], key: str, ident: str) -> int:
    """The ISO weeks in a row, newest first, whose snapshots hold ``ident`` under ``key``.

    ``snapshots[0]`` is the current run; 0 when it does not hold ``ident``.
    See ``streak_weeks`` for the rules.
    """
    if not snapshots or not _has(snapshots[0], key, ident):
        return 0
    return streak_weeks(snapshots[1:], key, ident, snapshot_day(snapshots[0])).held


@dataclass(frozen=True)
class Past:
    earlier: list[Snapshot]
    """Snapshots dated before the current run, newest first."""
    today: date | None


def repos_text(item: dict[str, object]) -> str:
    return ", ".join(strings_in(item, "repos"))


def line_suffix(item: dict[str, object]) -> str:
    line = item.get("line")
    return f":{line}" if isinstance(line, int) else ""
