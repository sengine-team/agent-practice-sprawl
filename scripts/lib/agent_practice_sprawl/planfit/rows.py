"""Compare a plan's planned figures with what landed, one row per figure."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.planbudget import (
    APPROVAL_VALID,
    BUDGET_COLUMNS,
    BUDGET_HEADING,
    BUDGET_ROWS,
    NEW_MODULES_ROW,
)
from agent_practice_sprawl.planmarkdown import (
    clean,
    find_section,
    number,
    split_sections,
    table_rows,
    unfenced,
)
from agent_practice_sprawl.planmodules import (
    MODULE_BUDGETS_HEADING,
    budget_rows,
    plan_units,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from agent_practice_sprawl.planmarkdown import Section

State = Literal["ok", "over", "unreadable", "not measured"]
Result = Literal["ok", "over", "unreadable"]
NEW_LINES_ROW: Final = "new lines"
IMPACT_HEADING: Final = "Sprawl budget impact"
UNITS_HEADING: Final = "Units"


@dataclass(frozen=True)
class Row:
    """One planned figure, its limit, what was measured and the verdict."""

    item: str
    planned: int | None
    limit: int | None
    measured: int | None
    state: State
    detail: str = ""


@dataclass(frozen=True)
class Measured:
    """What landed between base and head, in the plan's modules."""

    new_modules: tuple[str, ...]
    new_lines: int | None
    """None when the plan's ``## Units`` names no module."""
    module_net: Mapping[str, int]
    """Net lines added per module, test files under their test module."""
    module_lines: Mapping[str, int]
    """Lines per module at head, as ``check`` counts them."""


def plan_modules(text: str) -> frozenset[str]:
    """The module names in the plan's ``## Units`` ``modules`` cells."""
    units = plan_units(find_section(split_sections(text), UNITS_HEADING))
    return frozenset(name for unit in units for name in unit.modules)


def _approved(text: str) -> bool:
    return any(APPROVAL_VALID.fullmatch(line) for _, line in unfenced(text))


def _judge(
    item: str, planned: int | None, limit: int | None, measured: int, detail: str = ""
) -> Row:
    if planned is None or limit is None:
        return Row(item, planned, None, measured, "unreadable", detail)
    state: State = "over" if measured > limit else "ok"
    return Row(item, planned, limit, measured, state, detail)


def _with_tolerance(figure: int, tolerance: float) -> int:
    """Rounded first, so a float product such as 115.00000000000001 stays 115."""
    return math.floor(round(figure * (1 + tolerance), 6))


def _over_by(cell: str) -> int | None:
    """An empty or ``-`` cell is 0; any other cell without a number is None."""
    if clean(cell) in {"", "-"}:
        return 0
    return number(cell)


def _budget_rows(
    section: Section | None, text: str, measured: Measured, tolerance: float
) -> list[Row]:
    rows = [] if section is None else table_rows(section.lines)
    header = tuple(clean(cell).casefold() for cell in rows[0]) if rows else ()
    if header != BUDGET_COLUMNS:
        return [Row(f"## {BUDGET_HEADING}", None, None, None, "unreadable", "no table")]
    by_item = {clean(row[0]).casefold(): row for row in rows[1:]}
    approved = _approved(text)
    found: list[Row] = []
    for name, _ in BUDGET_ROWS:
        row = next((r for key, r in by_item.items() if key.startswith(name)), None)
        if row is None or len(row) != len(BUDGET_COLUMNS):
            found.append(Row(name, None, None, None, "unreadable", "missing row"))
        else:
            found.append(_budget_row(name, row, approved, measured, tolerance))
    return found


def _budget_row(
    name: str, row: Sequence[str], approved: bool, measured: Measured, tolerance: float
) -> Row:
    """One Complexity budget row; an approved ``Over by`` raises its limit."""
    planned, over_by = number(row[2]), _over_by(row[3])
    if name not in {NEW_MODULES_ROW, NEW_LINES_ROW}:
        return Row(name, planned, None, None, "not measured")
    if planned is None or over_by is None:
        return Row(name, planned, None, None, "unreadable", "unreadable figure")
    if name == NEW_MODULES_ROW:
        limit = planned + (over_by if approved else 0)
        names = ", ".join(measured.new_modules)
        return _judge(name, planned, limit, len(measured.new_modules), names)
    if measured.new_lines is None:
        return Row(name, planned, None, None, "unreadable", "no modules in ## Units")
    limit = _with_tolerance(planned, tolerance)
    if approved and over_by > 0:
        limit = max(limit, planned + over_by)
    return _judge(name, planned, limit, measured.new_lines)


def _module_budget_rows(section: Section | None, measured: Measured) -> list[Row]:
    if section is None:
        return []
    rows, problems = budget_rows(section)
    found = [
        Row(f"## {MODULE_BUDGETS_HEADING}", None, None, None, "unreadable", problem)
        for problem in problems
    ]
    for row in rows:
        item = f"module cap {row.module}"
        lines = measured.module_lines.get(row.module)
        if lines is None:
            found.append(Row(item, None, None, None, "unreadable", "unknown module"))
            continue
        cap = number(row.cap)
        found.append(_judge(item, cap, cap, lines))
    return found


def _impact_rows(
    section: Section | None,
    measured: Measured,
    tolerance: float,
    known: Collection[str],
) -> list[Row]:
    rows = [] if section is None else table_rows(section.lines)
    found: list[Row] = []
    for row in rows[1:]:
        name = clean(row[0])
        item = f"impact {name}"
        planned = number(row[1]) if len(row) > 1 else None
        if name not in known:
            found.append(Row(item, planned, None, None, "not measured"))
            continue
        if measured.new_lines is None:
            found.append(Row(item, planned, None, None, "unreadable", "no modules in ## Units"))  # fmt: skip
            continue
        limit = None if planned is None else _with_tolerance(planned, tolerance)
        found.append(_judge(item, planned, limit, measured.module_net.get(name, 0)))
    return found


def compare(
    text: str, measured: Measured, tolerance: float, known: Collection[str]
) -> list[Row]:
    """Every measurable and unmeasurable row of the plan, in plan order.

    ``known`` holds the module names in the toml at head.
    """
    sections = split_sections(text)
    return [
        *_budget_rows(
            find_section(sections, BUDGET_HEADING), text, measured, tolerance
        ),
        *_module_budget_rows(find_section(sections, MODULE_BUDGETS_HEADING), measured),
        *_impact_rows(
            find_section(sections, IMPACT_HEADING), measured, tolerance, known
        ),
    ]


def result(rows: Sequence[Row]) -> Result:
    """``unreadable`` beats ``over``, which beats ``ok``."""
    states = {row.state for row in rows}
    if "unreadable" in states:
        return "unreadable"
    return "over" if "over" in states else "ok"


__all__ = ["Measured", "Row", "compare", "plan_modules", "result"]
