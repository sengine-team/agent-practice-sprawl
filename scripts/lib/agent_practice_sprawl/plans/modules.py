"""The optional ``## Module budgets`` table: each cap against measured lines plus estimates."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.files import is_source, matches
from agent_practice_sprawl.lines import (
    count_lines,
    module_lines,
    module_of,
    module_of_test,
)
from agent_practice_sprawl.plans.markdown import clean, table_rows
from agent_practice_sprawl.plans.units import UNIT_COLUMNS
from agent_practice_sprawl.readers.gitcalls import run_git

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.plans.markdown import Section

MODULE_BUDGETS_HEADING: Final = "Module budgets"
BUDGET_COLUMNS: Final = ("module", "cap", "estimates", "grant")
BRIEF_ID: Final = re.compile(r"\bb-\d{8}-\d{4}-[0-9a-f]{4}\b")
ESTIMATE: Final = re.compile(r"([^\s:=]+)\s*[:=]\s*(\d+)")
CAP: Final = re.compile(r"\d+")
NONE_CELLS: Final = frozenset({"", "-", "none"})


class Unit(NamedTuple):
    """One ``## Units`` row: its id, the modules it may write and its check."""

    id: str
    modules: frozenset[str]
    check: str


def plan_units(section: Section | None) -> list[Unit]:
    """The units of a ``## Units`` table, or none when its header is not valid."""
    rows = [] if section is None else table_rows(section.lines)
    if not rows:
        return []
    header = tuple(clean(cell).casefold() for cell in rows[0])
    if header[: len(UNIT_COLUMNS)] != UNIT_COLUMNS:
        return []
    return [
        Unit(
            clean(row[0]),
            frozenset(n for n in re.split(r"[,\s]+", clean(row[2])) if n),
            row[5],
        )
        for row in rows[1:]
        if len(row) == len(header)
    ]


def git_files(root: Path) -> list[str] | None:
    """The tracked and untracked, unignored files ``check`` measures, or None
    when git cannot list them."""
    out = run_git(root, "ls-files", "-co", "--exclude-standard", "-z")
    if out is None:
        return None
    paths = {raw.decode("utf-8", errors="replace") for raw in out.split(b"\0") if raw}
    return sorted(path for path in paths if (root / path).is_file())


def measured_lines(
    root: Path, cfg: Config, names: Collection[str], listed: Sequence[str]
) -> dict[str, int]:
    """Lines of each named module, attached test files included, as ``check`` counts them."""
    source: list[str] = []
    tests: list[str] = []
    for path in listed:
        if matches(path, cfg.tests):
            if module_of_test(cfg, path) in names:
                tests.append(path)
        elif is_source(path, cfg) and module_of(cfg, path) in names:
            source.append(path)
    totals = module_lines(cfg, count_lines(root, source), count_lines(root, tests))
    return {name: totals.get(name, 0) for name in names}


class BudgetRow(NamedTuple):
    module: str
    cap: str
    estimates: str
    grant: str


def budget_rows(section: Section) -> tuple[list[BudgetRow], list[str]]:
    """The table's rows and the problems with its shape."""
    rows = table_rows(section.lines)
    header = tuple(clean(cell).casefold() for cell in rows[0]) if rows else ()
    if header != BUDGET_COLUMNS:
        return [], [
            f'"## {MODULE_BUDGETS_HEADING}" table must have columns '
            f"{' | '.join(BUDGET_COLUMNS)}"
        ]
    found: list[BudgetRow] = []
    problems: list[str] = []
    for row in rows[1:]:
        if len(row) != len(BUDGET_COLUMNS):
            problems.append(
                f'module budget row "{clean(row[0])}" has {len(row)} cells, '
                f"expected {len(BUDGET_COLUMNS)}"
            )
        else:
            found.append(BudgetRow(clean(row[0]), *row[1:]))
    return found, problems


def _estimates(row: BudgetRow) -> tuple[list[tuple[str, int]], list[str]]:
    if clean(row.estimates).casefold() in NONE_CELLS:
        return [], []
    found: list[tuple[str, int]] = []
    problems: list[str] = []
    for part in clean(row.estimates).split(","):
        match = ESTIMATE.fullmatch(part.strip())
        if match is None:
            problems.append(
                f'module {row.module}: estimate "{part.strip()}" must read <unit>: <lines>'
            )
        else:
            found.append((match[1], int(match[2])))
    return found, problems


def _unit_problems(
    row: BudgetRow, estimates: Sequence[tuple[str, int]], units: Mapping[str, Unit]
) -> list[str]:
    problems: list[str] = []
    for unit_id, _ in estimates:
        unit = units.get(unit_id)
        if unit is None:
            problems.append(
                f'module {row.module}: unit "{unit_id}" is not in the "## Units" table'
            )
        elif row.module not in unit.modules:
            problems.append(
                f"module {row.module}: unit {unit_id} does not list it in its modules"
            )
    return problems


def _cap_problems(
    row: BudgetRow, cap: int, added: int, measured: int, budget: int
) -> list[str]:
    problems: list[str] = []
    if measured + added > cap:
        problems.append(
            f"module {row.module}: measured {measured} + estimates {added} = "
            f"{measured + added} is over its cap {cap}"
        )
    if cap > budget and BRIEF_ID.search(row.grant) is None:
        problems.append(
            f"module {row.module}: cap {cap} is above budget_lines {budget} in "
            "agent-practice-sprawl.toml; name the grant brief "
            "(b-YYYYMMDD-HHMM-xxxx) in its grant cell"
        )
    return problems


def module_budget_problems(
    rows: Sequence[BudgetRow],
    units: Sequence[Unit],
    budgets: Mapping[str, int],
    measured: Mapping[str, int],
) -> list[str]:
    """Check each row's units, the modules they may write, its cap and its grant.

    ``budgets`` maps each module in ``agent-practice-sprawl.toml`` to its
    ``budget_lines``; ``measured`` holds the lines each named module has now.
    """
    by_id = {unit.id: unit for unit in units}
    problems: list[str] = []
    seen: set[str] = set()
    for row in rows:
        if row.module in seen:
            problems.append(f"module {row.module} has more than one module budget row")
            continue
        seen.add(row.module)
        if row.module not in budgets:
            problems.append(
                f'module budget row names module "{row.module}" not in '
                "agent-practice-sprawl.toml"
            )
            continue
        estimates, bad = _estimates(row)
        problems += bad + _unit_problems(row, estimates, by_id)
        cap = int(clean(row.cap)) if CAP.fullmatch(clean(row.cap)) else None
        if cap is None:
            problems.append(
                f'module {row.module}: cap "{clean(row.cap)}" is not a line count'
            )
            continue
        added = sum(lines for _, lines in estimates)
        problems += _cap_problems(
            row, cap, added, measured.get(row.module, 0), budgets[row.module]
        )
    return problems
