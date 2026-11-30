"""When each module's ``budget_lines`` was raised, read from git history.

One ``git log`` and one ``git cat-file --batch`` under one deadline; a cut-short read is a note.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.budget_guard.ceiling import tables
from agent_practice_sprawl.budget_guard.gitlog import (
    MAX_CONFIG_COMMITS,
    NAMES,
    Stop,
    fetch,
    prefix_of,
)
from agent_practice_sprawl.gitcalls import Deadline, git_result
from agent_practice_sprawl.names import CONFIG

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import date
    from pathlib import Path

RAISE_WINDOW_DAYS: Final = 30
HISTORY_SECONDS: Final = 5.0

type Budgets = dict[str, int]


@dataclass(frozen=True)
class Raise:
    module: str
    old: int
    new: int
    day: date


@dataclass(frozen=True)
class History:
    raises: tuple[Raise, ...]
    note: str | None  # why the history was cut short; None when all was read


def budgets_of(text: str) -> Budgets | None:
    """Each module's ``budget_lines`` in a config text; None when unreadable."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None
    found: Budgets = {}
    for table in tables(data.get("module")):
        name, lines = table.get("name"), table.get("budget_lines")
        if isinstance(name, str) and type(lines) is int:
            found[name] = lines
    return found


def _raised(old: Budgets, new: Budgets, day: date) -> list[Raise]:
    """Each module's increase, unless cuts (removed budgets net of added ones) cover them."""
    both = sorted(old.keys() & new.keys())
    ups = [Raise(n, old[n], new[n], day) for n in both if new[n] > old[n]]
    downs = sum(max(old[n] - new[n], 0) for n in both)
    gone = sum(old[n] for n in old.keys() - new.keys())
    downs += max(gone - sum(new[n] for n in new.keys() - old.keys()), 0)
    return [] if downs >= sum(r.new - r.old for r in ups) else ups


def _version(candidates: Sequence[bytes | None]) -> Budgets | None:
    """The config in one commit: the new name's blob, else the former name's."""
    blob = next((value for value in candidates if value is not None), None)
    return None if blob is None else budgets_of(blob.decode("utf-8", errors="replace"))


def _early(raises: Sequence[Raise]) -> tuple[Raise, ...]:
    """Each ``(module, old, new)`` once, at its earliest day, in day order."""
    by_day = sorted(raises, key=lambda r: r.day, reverse=True)
    first = {(r.module, r.old, r.new): r for r in by_day}
    return tuple(sorted(first.values(), key=lambda r: (r.day, r.module, r.new)))


def _step(
    found: Sequence[Raise], old: Budgets | None, new: Budgets | None, day: date
) -> list[Raise]:
    """``found`` less raises ``new`` undoes (a change to their old limit or below) or adds again, plus this step's raises."""
    if old is None or new is None:
        return [*found]
    changed = {n: new[n] for n in old.keys() & new.keys() if new[n] != old[n]}
    kept = [r for r in found if r.module in old or r.module not in new]
    kept = [r for r in kept if changed.get(r.module, r.new) > r.old]
    return kept + _raised(old, new, day)


def _committed(
    commits: Sequence[tuple[str, date]], blobs: Sequence[bytes | None], *, shallow: bool
) -> tuple[list[Raise], list[str]]:
    """Compare each commit, oldest first, with its first parent; return raises and notes."""
    found: list[Raise] = []
    notes: list[str] = []
    width = len(NAMES)
    for index in reversed(range(len(commits))):
        start = 2 * width * index
        now = blobs[start : start + width]
        before = blobs[start + width : start + 2 * width]
        if all(blob is None for blob in before):
            if shallow and any(blob is not None for blob in now):
                notes.append("shallow clone: a commit's parent is missing")
            continue
        found = _step(found, _version(before), _version(now), commits[index][1])
    return found, notes


def read_raises(root: Path, today: date, deadline: Deadline | None = None) -> History:
    """Every raise since each module's latest addition and not undone, plus an uncommitted one as today."""
    budget = Deadline(HISTORY_SECONDS) if deadline is None else deadline
    prefix = prefix_of(root, budget)
    if isinstance(prefix, Stop):
        return History((), prefix.note)
    fetched = fetch(root, budget, prefix)
    if isinstance(fetched, Stop):
        return History((), fetched.note)
    commits, blobs = fetched
    shallow = git_result(root, ["rev-parse", "--is-shallow-repository"], budget)
    is_shallow = shallow is not None and shallow.stdout.strip() == b"true"
    found, notes = _committed(commits, blobs, shallow=is_shallow)
    found = _step(found, _version(blobs[-len(NAMES) :]), _worktree(root), today)
    if len(commits) >= MAX_CONFIG_COMMITS:
        notes.append(f"only the latest {MAX_CONFIG_COMMITS} config commits were read")
    if budget.ran_out:
        notes.append("git ran out of time")
    return History(_early(found), "; ".join(dict.fromkeys(notes)) or None)


def _worktree(root: Path) -> Budgets | None:
    try:
        return budgets_of((root / CONFIG).read_text(encoding="utf-8"))
    except OSError:
        return None


def due_modules(raises: Sequence[Raise]) -> dict[str, tuple[Raise, Raise]]:
    """Per module, its latest pair of consecutive raises within the window."""
    by_module: dict[str, list[Raise]] = {}
    for item in sorted(raises, key=lambda r: r.day):
        by_module.setdefault(item.module, []).append(item)
    due: dict[str, tuple[Raise, Raise]] = {}
    for module, items in by_module.items():
        for earlier, later in pairwise(items):
            if (later.day - earlier.day).days <= RAISE_WINDOW_DAYS:
                due[module] = (earlier, later)
    return due
