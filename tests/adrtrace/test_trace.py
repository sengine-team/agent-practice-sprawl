from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.checks.registry import adr_trace_source
from agent_practice_sprawl.config import load_config
from agent_practice_sprawl.decisions.trace import ADR_TRACE

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TOML = '[growth]\nmode = "observe"\n'
SINCE = TOML + "[adr_trace]\nsince = 2026-12-10\n"
RULE = "id: no-print\nlanguage: python\nrule:\n  pattern: print($A)\n"
TEST = "def test_one() -> None:\n    pass\n"
REC = "docs/adr/0001-use-x.md"


def record(extra: str, status: str = "accepted", date: str = "2026-12-02") -> str:
    return f"---\nstatus: {status}\ndate: {date}\n{extra}---\n\n# Use x\n"


@pytest.fixture
def root(git_repo: Callable[[dict[str, str]], Path]) -> Path:
    return git_repo(
        {
            "agent-practice-sprawl.toml": TOML,
            "src/a.py": "x = 1\n",
            "rules/no-print.yml": RULE,
            "tests/test_a.py": TEST,
        }
    )


def problems(root: Path, text: str, toml: str = TOML) -> set[str]:
    (root / "agent-practice-sprawl.toml").write_text(toml, encoding="utf-8")
    (root / "docs/adr").mkdir(parents=True, exist_ok=True)
    (root / REC).write_text(text, encoding="utf-8")
    shared = SharedInputs(files=[], test_files=[])
    result = adr_trace_source(root, load_config(root), shared)
    return {ident.removeprefix(f"{REC}::") for ident in result.counts[ADR_TRACE]}


def test_traced_record_has_no_problem(root: Path) -> None:
    ids = "[section:adr-trace, rule:no-print, test:tests/test_a.py::test_one]"
    text = record(f"applies_to: [src/**]\nenforced_by: {ids}\n")
    assert problems(root, text) == set()


def test_missing_keys_fire(root: Path) -> None:
    assert problems(root, record("")) == {"no applies_to", "no enforced_by"}


def test_since_exempts_only_older_records(root: Path) -> None:
    assert problems(root, record(""), SINCE) == set()
    newer = record("", date="2026-12-11")
    assert problems(root, newer, SINCE) == {"no applies_to", "no enforced_by"}


def test_stale_glob_fires(root: Path) -> None:
    text = record("applies_to: [src/**, gone/**]\nenforced_by: [manual:review]\n")
    assert problems(root, text) == {"stale glob gone/**"}


def test_each_unknown_id_fires(root: Path) -> None:
    ids = (
        "  - section:no-such-section\n  - rule:no-such-rule\n"
        "  - test:tests/missing.py\n  - test:tests/test_a.py::test_two\n"
        "  - lint:ruff:E501\n  - manual:review\n"
    )
    text = record(f"applies_to: [src/**]\nenforced_by:\n{ids}")
    assert problems(root, text) == {
        "unknown section:no-such-section",
        "unknown rule:no-such-rule",
        "unknown test:tests/missing.py",
        "unknown test:tests/test_a.py::test_two",
    }


@pytest.mark.parametrize("status", ["proposed", "rejected", "superseded"])
def test_non_accepted_records_are_skipped(root: Path, status: str) -> None:
    assert problems(root, record("", status=status)) == set()
