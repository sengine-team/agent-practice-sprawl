"""``agent-practice-sprawl check`` runs the ceiling and repeated-raise checks."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline, Entry, save_baseline
from agent_practice_sprawl.cli import main
from gitrepo import commit, config, init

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


@pytest.mark.parametrize(
    ("override", "severity", "status"), [(False, "fail", 1), (True, "warn", 0)]
)
def test_check_honors_budget_and_cap_severity(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    override: bool,
    severity: str,
    status: int,
) -> None:
    root = init(tmp_path / "r")
    checks = ("module-budget", "redesign-due", "accepted-cap")
    settings = "\n[guardrails]\nmax_accepted = 0\n"
    if override:
        settings += "".join(
            f'\n[sections.{kind}]\nseverity = "warn"\n' for kind in checks
        )
    today = date.today()
    entry = Entry(
        1,
        "temporary accepted entry for testing",
        today.isoformat(),
        (today + timedelta(days=7)).isoformat(),
    )
    save_baseline(root, Baseline(sections={"functions": {"a/a.py::f": entry}}))
    for lines, day in ((10, "2026-01-01"), (20, "2026-01-05"), (30, "2026-01-10")):
        commit(
            root,
            {
                "agent-practice-sprawl.toml": config(a=lines) + settings,
                "a/a.py": "x = 1\n" * 31,
            },
            day,
        )
    actual = main(["check", "--root", str(root), "--format", "json", "--no-update"])
    findings = json.loads(capsys.readouterr().out)["findings"]
    assert {
        item["kind"]: item["severity"] for item in findings if item["kind"] in checks
    } == dict.fromkeys(checks, severity)
    assert actual == status
