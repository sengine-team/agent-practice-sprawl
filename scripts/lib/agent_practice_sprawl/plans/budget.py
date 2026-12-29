"""The complexity-budget rules: row limits, reasons and approval lines."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.plans.markdown import unfenced
from agent_practice_sprawl.plans.tables import clean, number, table_rows, words

if TYPE_CHECKING:
    from agent_practice_sprawl.plans.markdown import Section

MIN_WORDS: Final = 5
BUDGET_COLUMNS: Final = ("item", "budget", "planned", "over by", "reason")
NEW_MODULES_ROW: Final = "new modules or packages"
"""Its limit comes from ``[plans] new_modules``, not from the plan's own column."""
BUDGET_ROWS: Final[tuple[tuple[str, int | None], ...]] = (
    (NEW_MODULES_ROW, None),
    ("new external services or daemons", 0),
    ("new protocols or wire formats", 0),
    ("new abstraction layers or wrappers around a framework", 0),
    ("new lines", None),
)
APPROVAL_LINE: Final = re.compile(r"^\s*(?:Owner|Overseer) approved over-budget items:")
APPROVAL_VALID: Final = re.compile(
    r"\s*(?:Owner approved over-budget items:|"
    r"Overseer approved over-budget items:\s*(?P<overseer>[^:\s]+):)"
    r'\s*\d{4}-\d{2}-\d{2}:\s*"[^"]*[^"\s][^"]*"\s*'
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


def budget_problems(
    section: Section, text: str, new_modules: int, overseer: str | None
) -> list[str]:
    """Check declared counts; the planner identifies which formats are shared contracts."""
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
    for name, row_limit in BUDGET_ROWS:
        fixed = new_modules if name == NEW_MODULES_ROW else row_limit
        row_problem, over = _row_problem(by_item, name, fixed)
        over_rows += over
        problems += row_problem
    if over_rows:
        problems += _approval_problems(text, overseer)
    return problems


def _row_problem(
    by_item: dict[str, list[str]], name: str, fixed: int | None
) -> tuple[list[str], bool]:
    """The row's problem, if any, and whether it is over budget."""
    row = next((r for key, r in by_item.items() if key.startswith(name)), None)
    if row is None:
        return [f'missing row "{name}"'], False
    if len(row) != CELLS or not _is_over(row[2], row[1], row[3], fixed):
        return [], False
    if words(row[4]) < MIN_WORDS:
        return [f'row "{name}" over budget without reason'], True
    return [], True


def _approval_problems(text: str, overseer: str | None) -> list[str]:
    lines = [line for _, line in unfenced(text) if APPROVAL_LINE.match(line)]
    for line in lines:
        if (found := APPROVAL_VALID.fullmatch(line)) and found["overseer"] in (
            None,
            overseer,
        ):
            return []
    if overseer is not None:
        return [
            "over-budget rows need a dated, quoted approval from the owner or "
            f"the scoped overseer ({overseer})"
        ]
    if not lines:
        return ['over-budget rows but no "Owner approved over-budget items" line']
    if any(line.lstrip().startswith("Overseer") for line in lines):
        return [
            "over-budget rows need a dated, quoted approval from the owner or the overseer granted this plan by the workflow"
        ]
    return [
        '"Owner approved over-budget items" line must read '
        '<YYYY-MM-DD>: "<the owner\'s words>"'
    ]
