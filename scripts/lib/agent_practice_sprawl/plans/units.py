"""The ``## Units`` table rules: columns, a skeleton row and known module names."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import load_config
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.plans.markdown import clean, table_rows

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.plans.markdown import Section

UNIT_COLUMNS: Final = ("id", "title", "modules", "depends_on", "skeleton", "check")
AGENT_OPS_COLUMNS: Final = ("tier", "mode", "irreversibility", "config_writes")
YES: Final = frozenset({"yes", "y", "true", "x", "skeleton"})


def _is_skeleton(cell: str) -> bool:
    return clean(cell).casefold() in YES


def _module_problems(row: list[str], known: frozenset[str]) -> list[str]:
    names = [n for n in re.split(r"[,\s]+", clean(row[2])) if n]
    return [
        f'unit {clean(row[0])} names module "{n}" not in agent-practice-sprawl.toml'
        for n in names
        if n not in known
    ]


def units_problems(section: Section, known: frozenset[str] | None) -> list[str]:
    """Return the problems of a ``## Units`` section."""
    rows = table_rows(section.lines)
    header = tuple(clean(cell).casefold() for cell in rows[0]) if rows else ()
    extras = header[len(UNIT_COLUMNS) :]
    if header[: len(UNIT_COLUMNS)] != UNIT_COLUMNS or not (
        set(extras) <= set(AGENT_OPS_COLUMNS) and len(set(extras)) == len(extras)
    ):
        return [
            f'"## Units" table must have columns {" | ".join(UNIT_COLUMNS)}'
            f" then any of {' | '.join(AGENT_OPS_COLUMNS)} once each"
        ]
    width = len(header)
    problems = [
        f"unit {clean(row[0])} has {len(row)} cells, expected {width}"
        for row in rows[1:]
        if len(row) != width
    ]
    units = [row for row in rows[1:] if len(row) == width]
    if len(units) > 1 and not any(_is_skeleton(row[4]) for row in units):
        problems.append('"## Units" table lists several units but no skeleton row')
    if known is not None:
        for row in units:
            problems += _module_problems(row, known)
    return problems


def module_names(root: Path) -> frozenset[str] | None:
    """Return the module names in ``agent-practice-sprawl.toml``, or None when it is absent."""
    if not (root / CONFIG).is_file():
        return None
    return frozenset(module.name for module in load_config(root).modules)
