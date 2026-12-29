from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.config import load_config
from agent_practice_sprawl.plans.impact import RepoView
from agent_practice_sprawl.plans.lint import plan_findings
from agent_practice_sprawl.plans.rules import lint_plan
from test_planlint import good

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TOML = """[growth]
mode = "observe"
source = ["**/*.py"]
tests = ["tests/**"]
[[module]]
name = "core"
paths = ["src/pkg/core.py"]
budget_lines = 10
reason = "r"
[[module]]
name = "ui"
paths = ["src/pkg/ui.py"]
budget_lines = 100
reason = "r"
[[module]]
name = "tests.core"
paths = []
tests = ["tests/test_core.py"]
budget_lines = 3
reason = "r"
[[module]]
name = "tests.ui"
paths = []
tests = ["tests/test_ui.py"]
budget_lines = 100
reason = "r"
"""
FILES = {
    "agent-practice-sprawl.toml": TOML,
    "src/pkg/__init__.py": "",
    "src/pkg/core.py": "A = 1\nB = 2\nC = 3\nD = 4\nE = 5\n",
    "src/pkg/ui.py": "from pkg.core import A\n",
    "tests/test_core.py": "from pkg import core\n\ndef test_a():\n    assert core.A\n",
    "tests/test_ui.py": "import pkg.core\nfrom pkg.ui import A\n",
}
UNITS = """## Units

| id | title | modules | depends_on | skeleton | check |
|---|---|---|---|---|---|
| u1 | a | core, tests.core | | yes | just test |
| u2 | b | ui | u1 | no | pytest tests/test_ui.py |
"""
GRANT = "b-20261214-2251-5f62"
BUDGETS = f"""## Module budgets

| module | cap | estimates | grant |
|---|--:|---|---|
| core | 20 | u1: 5 | {GRANT} |
| tests.core | 6 | u1=3 | {GRANT} |
"""
CROSS = (
    "unit u1 changes modules that tests/test_ui.py (tests.ui) import; "
    "list tests.ui in its modules or run those tests in its check"
)


@pytest.fixture
def repo(git_repo: Callable[[dict[str, str]], Path]) -> Path:
    return git_repo(FILES)


def plan(budgets: str = BUDGETS, units: str = UNITS) -> str:
    return good(f"{units}\n{budgets}")


def test_budgets_within_caps_and_granted_pass(repo: Path) -> None:
    fixed = UNITS.replace("just test", "just test `tests/test_ui.py::test_a`")
    assert lint_plan(plan(units=fixed), repo) == []
    longer = UNITS.replace("just test", "just test tests/test_ui.pyx")
    assert CROSS in lint_plan(plan(units=longer), repo)


def test_cross_module_test_and_full_test_module_are_flagged(repo: Path) -> None:
    assert lint_plan(plan(""), repo) == [
        "test module tests.core is at its cap (3 of 3 lines) and unit u1 writes it; "
        'give it a "## Module budgets" row',
        CROSS,
    ]
    named = UNITS.replace("core, tests.core", "core, tests.core, tests.ui")
    assert lint_plan(plan(units=named), repo) == []


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        (
            "| 20 |",
            "| 9 |",
            "module core: measured 5 + estimates 5 = 10 is over its cap 9",
        ),
        (
            f"| 20 | u1: 5 | {GRANT} |",
            "| 20 | u1: 5 | - |",
            "module core: cap 20 is above budget_lines 10 in agent-practice-sprawl.toml; "
            "name the grant brief (b-YYYYMMDD-HHMM-xxxx) in its grant cell",
        ),
        ("u1: 5", "u9: 5", 'module core: unit "u9" is not in the "## Units" table'),
        ("u1: 5", "u2: 5", "module core: unit u2 does not list it in its modules"),
        (
            "u1: 5",
            "u1 five",
            'module core: estimate "u1 five" must read <unit>: <lines>',
        ),
        ("| 20 |", "| many |", 'module core: cap "many" is not a line count'),
        (
            f"| 20 | u1: 5 | {GRANT} |",
            f"| 20 {GRANT} | u1: 5 | {GRANT} |",
            f'module core: cap "20 {GRANT}" is not a line count',
        ),
        ("u1: 5", "u1: 1,200", 'module core: estimate "200" must read <unit>: <lines>'),
        (
            "| core | 20",
            "| ghost | 20",
            'module budget row names module "ghost" not in agent-practice-sprawl.toml',
        ),
        (
            "| tests.core | 6",
            "| core | 6",
            "module core has more than one module budget row",
        ),
        (
            "| module | cap |",
            "| module | limit |",
            '"## Module budgets" table must have columns module | cap | estimates | grant',
        ),
        (
            f"u1=3 | {GRANT} |",
            "u1=3 |",
            'module budget row "tests.core" has 3 cells, expected 4',
        ),
    ],
)
def test_module_budget_problems(repo: Path, old: str, new: str, problem: str) -> None:
    assert problem in lint_plan(plan(BUDGETS.replace(old, new)), repo)


def test_module_budgets_need_units_and_config(repo: Path) -> None:
    assert lint_plan(plan(units=""), repo) == [
        '"## Module budgets" needs a "## Units" table'
    ]
    (repo / "agent-practice-sprawl.toml").unlink()
    assert lint_plan(plan(units=""), repo) == [
        '"## Module budgets" needs agent-practice-sprawl.toml'
    ]


def test_python_roots_name_modules_from_the_root(repo: Path) -> None:
    (repo / "src/pkg/__init__.py").unlink()
    toml = repo / "agent-practice-sprawl.toml"
    toml.write_text(TOML + '[graph]\npython_roots = ["src"]\n', encoding="utf-8")
    assert CROSS in lint_plan(plan(), repo)


def test_sidecar_plans_measure_the_app_checkout(repo: Path, tmp_path: Path) -> None:
    state = tmp_path / "state"
    (state / "docs/x/plans").mkdir(parents=True)
    (state / "agent-practice-sprawl.toml").write_text(TOML, encoding="utf-8")
    text = plan(BUDGETS.replace("| 20 |", "| 9 |"))
    over = "module core: measured 5 + estimates 5 = 10 is over its cap 9"
    assert over in lint_plan(text, state, view=RepoView(repo))
    (state / "docs/x/plans/a.md").write_text(text, encoding="utf-8")
    cfg = load_config(state)
    found, _ = plan_findings(state, cfg, None, app_root=repo)
    assert over in [f.detail for f in found]


def test_units_outside_git_are_not_measured(tmp_path: Path) -> None:
    (tmp_path / "agent-practice-sprawl.toml").write_text(TOML, encoding="utf-8")
    (problem,) = lint_plan(plan(), tmp_path)
    assert problem.endswith("so module budgets were not checked")
    assert lint_plan(plan(""), tmp_path) == []
