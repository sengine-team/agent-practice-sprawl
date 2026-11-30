"""``agent-practice-sprawl check`` runs the ceiling and repeated-raise checks."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.cli import main
from gitrepo import budgets, commit, config, init

if TYPE_CHECKING:
    from pathlib import Path


def run(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, set[str]]:
    status = main(["check", "--root", str(root), "--format", "json", "--no-update"])
    found = json.loads(capsys.readouterr().out)["findings"]
    return status, {item["kind"] for item in found}


@pytest.mark.parametrize(("mode", "code"), [("enforce", 1), ("observe", 0)])
def test_check_lists_ceiling_and_exits_by_mode(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], mode: str, code: int
) -> None:
    root = init(tmp_path / "r")
    text = config(big=9000).replace("enforce", mode)
    commit(
        root,
        {"agent-practice-sprawl.toml": text, "big/a.py": "x = 1\n" * 4001},
        "2026-01-01",
    )
    status, found = run(root, capsys)
    assert (status, "module-ceiling" in found) == (code, True)


def test_check_lists_redesign_due_for_two_close_raises(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = init(tmp_path / "r")
    budgets(root, (10, "2026-01-01"), (20, "2026-01-05"), (30, "2026-01-10"))
    assert "redesign-due" in run(root, capsys)[1]
