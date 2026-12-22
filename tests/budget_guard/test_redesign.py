"""The redesign-due check and the owner's approval line."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.budget_guard.redesign import redesign_findings
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.config import load_config
from gitrepo import budgets, commit, config, git, init

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.findings import Finding

TODAY = date(2026, 6, 1)
WORDS = '"the parser needs a new shape, agreed"'


def approval(module: str = "a", day: str = "2026-01-10") -> str:
    return f"Owner approved redesign of {module}: {day}: {WORDS}\n"


def due_repo(tmp_path: Path, last: str = "2026-01-10") -> Path:
    root = init(tmp_path / "r")
    budgets(root, (10, "2026-01-01"), (20, "2026-01-05"), (30, last))
    return root


def summary(f: Finding) -> tuple[str, str, str]:
    return f.kind, f.identity, f.severity


def run(root: Path, since: str = "HEAD") -> list[Finding]:
    return redesign_findings(root, load_config(root), since, TODAY)


def test_two_raises_within_30_days_fail(tmp_path: Path) -> None:
    (finding,) = run(due_repo(tmp_path))
    assert summary(finding) == ("redesign-due", "a", "fail")
    detail = "budget_lines raised on 2026-01-05 and 2026-01-10, within 30 days: redesign due; record a dated approval in a plan from the owner or the overseer granted this module by the workflow"
    assert finding.detail == detail
    assert run(due_repo(tmp_path / "later", last="2026-02-05")) == []


@pytest.mark.parametrize(
    ("text", "kinds"),
    [
        (approval(day="2026-01-10"), []),
        (approval(day="2026-01-09"), ["redesign-due"]),
        (f"```\n{approval()}```\n", ["redesign-due"]),
    ],
    ids=["on-trigger-day", "before-trigger", "in-code-fence"],
)
def test_only_a_dated_unfenced_approval_counts(
    tmp_path: Path, text: str, kinds: list[str]
) -> None:
    root = due_repo(tmp_path)
    commit(root, {"docs/plans/p.md": text}, "2026-01-11")
    assert [f.kind for f in run(root)] == kinds


@pytest.mark.parametrize("bad", ['2026-01-10: ""', '2026-13-45: "words"'])
def test_malformed_approval_fails_and_the_module_stays_due(
    tmp_path: Path, bad: str
) -> None:
    root = due_repo(tmp_path)
    text = f"Owner approved redesign of a: {bad}\n"
    commit(root, {"docs/plans/p.md": text}, "2026-01-11")
    found = {(f.kind, f.identity): f for f in run(root)}
    assert set(found) == {("redesign-due", "a"), ("redesign-due", "docs/plans/p.md")}
    detail = found["redesign-due", "docs/plans/p.md"].detail
    assert "Owner approved redesign of <module>: <YYYY-MM-DD>:" in detail


def test_new_approval_line_warns_against_since(tmp_path: Path) -> None:
    root = due_repo(tmp_path)
    git(root, "branch", "base")
    commit(root, {"docs/plans/p.md": approval()}, "2026-01-11")
    (finding,) = run(root, since="base")
    assert summary(finding) == ("redesign-approval", "docs/plans/p.md", "warn")
    assert finding.detail.startswith("approval added or changed: Owner approved")
    assert run(root, since="HEAD") == []


def test_unread_history_warns(tmp_path: Path) -> None:
    origin = due_repo(tmp_path)
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "--depth", "1", f"file://{origin}", str(clone))
    (finding,) = run(clone)
    assert summary(finding) == ("redesign-due", "history", "warn")
    assert finding.detail.startswith("raise history not fully read: ")


def test_check_counts_delegated_redesign_only_for_its_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = due_repo(tmp_path)
    path = "docs/plans/p.md"
    line = approval().replace(
        "Owner approved redesign of a:",
        "Overseer approved redesign of a: public-domain:",
    )
    git(root, "switch", "-c", "review")
    commit(root, {path: line}, "2026-01-11")
    cmd = ["check", "--root", str(root), "--no-update"]
    env = "AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT"
    root_env = "AGENT_PRACTICE_SPRAWL_APPROVAL_ROOT"
    monkeypatch.delenv(env, raising=False)
    monkeypatch.delenv(root_env, raising=False)
    main(cmd)
    assert "redesign-due a:" in capsys.readouterr().out
    monkeypatch.setenv(env, "redesign:b=public-domain")
    main(cmd)
    assert "redesign-due a:" in capsys.readouterr().out
    monkeypatch.setenv(env, "redesign:a=public-domain")
    main(cmd)
    out = capsys.readouterr().out
    assert "redesign-due a:" not in out
    assert "redesign-approval docs/plans/p.md:" in out
    monkeypatch.setenv(root_env, str(root.parent))
    main(cmd)
    assert "redesign-due a:" in capsys.readouterr().out
    monkeypatch.setenv(root_env, str(root))
    main(cmd)
    assert "redesign-due a:" not in capsys.readouterr().out


def test_removed_module_gives_no_finding(tmp_path: Path) -> None:
    root = due_repo(tmp_path)
    commit(root, {"agent-practice-sprawl.toml": config(b=5)}, "2026-01-11")
    assert run(root) == []
