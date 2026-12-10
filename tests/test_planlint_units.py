from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.planlint import lint_plan
from test_planlint import TOML, good

if TYPE_CHECKING:
    from pathlib import Path


def test_units_table_checked_against_sprawl_modules(tmp_path: Path) -> None:
    (tmp_path / "agent-practice-sprawl.toml").write_text(TOML, encoding="utf-8")
    two = good("### Task 1\n\n### Task 2\n")
    assert lint_plan(two, tmp_path) == []
    head = "## Units\n\n| id | title | modules | depends_on | skeleton | check |\n|---|---|---|---|---|---|\n"
    bad = good(f"{head}| u1 | a | core, ghost | | no | t |\n")
    two_rows = good(
        f"{head}| u1 | a | core | | no | t |\n| u2 | b | core | | no | t |\n"
    )
    assert lint_plan(two_rows, tmp_path) == [
        '"## Units" table lists several units but no skeleton row'
    ]
    assert lint_plan(bad, tmp_path) == [
        'unit u1 names module "ghost" not in agent-practice-sprawl.toml',
    ]
    ok = good(f"{head}| u1 | a | `core` | | yes | t |\n")
    assert lint_plan(ok, tmp_path) == []
    wrong = good("## Units\n\n| id | title |\n|---|---|\n| u1 | a |\n")
    assert lint_plan(wrong, tmp_path) == [
        '"## Units" table must have columns id | title | modules | depends_on | skeleton | check'
    ]


def test_progress_section_needs_execplan_siblings(tmp_path: Path) -> None:
    text = good("## Progress\n\n- [ ] one\n\n## Surprises & Discoveries\n\nnone\n")
    assert lint_plan(text, tmp_path) == [
        '"## Progress" needs a "## Decision log" section',
        '"## Progress" needs a "## Outcomes" section',
    ]
