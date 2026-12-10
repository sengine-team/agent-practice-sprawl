from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.planlint import lint_plan
from test_planlint import TOML, good

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("extra_columns", "extra_cells"),
    [("", ""), (" | mode | irreversibility", " | build | 1")],
)
def test_units_table(tmp_path: Path, extra_columns: str, extra_cells: str) -> None:
    (tmp_path / "agent-practice-sprawl.toml").write_text(TOML, encoding="utf-8")
    header = f"| id | title | modules | depends_on | skeleton | check{extra_columns} |"
    width = header.count("|") - 1
    plan = good(
        f"## Units\n\n{header}\n|{'---|' * width}\n"
        f"| u1 | a | `core` | | yes | t{extra_cells} |\n"
        f"| u2 | b | core | u1 | no | t{extra_cells} |\n"
    )
    assert lint_plan(plan, tmp_path) == []
    assert lint_plan(plan.replace("| yes |", "| no |"), tmp_path) == [
        '"## Units" table lists several units but no skeleton row'
    ]
    assert lint_plan(plan.replace("`core`", "core, ghost"), tmp_path) == [
        'unit u1 names module "ghost" not in agent-practice-sprawl.toml'
    ]
    assert lint_plan(plan.replace(f"| t{extra_cells} |", "|", 1), tmp_path) == [
        f"unit u1 has 5 cells, expected {width}"
    ]
    (problem,) = lint_plan(plan.replace("| check", "| check | other"), tmp_path)
    assert problem.endswith("with optional trailing columns mode | irreversibility")


def test_progress_section_needs_execplan_siblings(tmp_path: Path) -> None:
    text = good("## Progress\n\n- [ ] one\n\n## Surprises & Discoveries\n\nnone\n")
    assert lint_plan(text, tmp_path) == [
        '"## Progress" needs a "## Decision log" section',
        '"## Progress" needs a "## Outcomes" section',
    ]
