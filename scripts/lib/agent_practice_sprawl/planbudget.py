"""The complexity-budget rules: row limits, reasons and the owner approval line."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.planmarkdown import (
    clean,
    number,
    table_rows,
    unfenced,
    words,
)

if TYPE_CHECKING:
    from agent_practice_sprawl.planmarkdown import Section

MIN_WORDS: Final = 5
BUDGET_COLUMNS: Final = ("item", "budget", "planned", "over by", "reason")
BUDGET_ROWS: Final[tuple[tuple[str, int | None], ...]] = (
    ("new modules or packages", 3),
    ("new external services or daemons", 0),
    ("new protocols or wire formats", 0),
    ("new abstraction layers or wrappers around a framework", 0),
    ("new lines", None),
)
OWNER_LINE: Final = re.compile(r"^\s*Owner approved over-budget items:.*$", re.M)
OWNER_VALID: Final = re.compile(
    r'^\s*Owner approved over-budget items:\s*\d{4}-\d{2}-\d{2}:\s*"[^"]*\S[^"]*"\s*$'
)
CELLS: Final = len(BUDGET_COLUMNS)
BUDGET_HEADING: Final = "Complexity budget"


def _is_over(planned: str, budget: str, over_by: str, fixed: int | None) -> bool:
    """A row is over when it says so, or when planned exceeds the budget."""
    over = number(over_by)
    if over is not None and over > 0:
        return True
    limit = fixed if fixed is not None else number(budget)
    count = number(planned)
    return limit is not None and count is not None and count > limit


def budget_problems(section: Section, text: str) -> list[str]:
    rows = table_rows(section.lines)
    header = [clean(cell).casefold() for cell in rows[0]] if rows else []
    if tuple(header) != BUDGET_COLUMNS:
        return [
            f'"## {BUDGET_HEADING}" table must have columns {" | ".join(BUDGET_COLUMNS)}'
        ]
    problems: list[str] = []
    by_item: dict[str, list[str]] = {}
    for row in rows[1:]:
        by_item[clean(row[0]).casefold()] = row
        if len(row) != CELLS:
            problems.append(
                f'row "{clean(row[0])}" has {len(row)} cells, expected {CELLS}'
            )
    over_rows = 0
    for name, fixed in BUDGET_ROWS:
        row = next((r for key, r in by_item.items() if key.startswith(name)), None)
        if row is None:
            problems.append(f'missing row "{name}"')
        elif len(row) == CELLS and _is_over(row[2], row[1], row[3], fixed):
            over_rows += 1
            if words(row[4]) < MIN_WORDS:
                problems.append(f'row "{name}" over budget without reason')
    if over_rows:
        problems += _owner_problems(text)
    return problems


def _owner_problems(text: str) -> list[str]:
    lines = [line for _, line in unfenced(text) if OWNER_LINE.match(line)]
    if not lines:
        return ['over-budget rows but no "Owner approved over-budget items" line']
    if not any(OWNER_VALID.match(line) for line in lines):
        return [
            '"Owner approved over-budget items" line must read '
            '<YYYY-MM-DD>: "<the owner\'s words>"'
        ]
    return []
