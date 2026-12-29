"""The 4,000-line ceiling per module and the owner's sign-off for it."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.budget_guard.ceiling import ceiling_findings
from agent_practice_sprawl.checks.measurement import measure
from agent_practice_sprawl.config import load_config
from gitrepo import config

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from agent_practice_sprawl.findings import Finding

    type GitRepo = Callable[[dict[str, str]], Path]

NOW = date(2026, 12, 1)
REASON = "the parser really is one indivisible unit"


def write(root: Path, extra: str = "") -> None:
    (root / "agent-practice-sprawl.toml").write_text(
        config(big=9000) + extra, encoding="utf-8"
    )


def judge(root: Path, lines: int, name: str = "big") -> list[Finding]:
    return ceiling_findings(root, load_config(root), {name: lines}, NOW)


@pytest.mark.parametrize(
    ("lines", "severities"),
    [(2500, []), (2501, ["warn"]), (4000, ["warn"]), (4001, ["fail"])],
)
def test_soft_target_warns_and_ceiling_fails(
    tmp_path: Path, lines: int, severities: list[str]
) -> None:
    write(tmp_path)
    found = judge(tmp_path, lines)
    assert [(f.kind, f.identity, f.severity) for f in found] == [
        ("module-ceiling", "big", sev) for sev in severities
    ]
    if severities == ["fail"]:
        assert found[0].detail.startswith("4001 source lines, over the 4000 ceiling")
    if severities == ["warn"]:
        assert found[0].detail == (
            f"{lines} source lines, over the 2500 soft target; consider splitting it"
        )


def test_tests_do_not_count(git_repo: GitRepo) -> None:
    root = git_repo(
        {
            "agent-practice-sprawl.toml": config(big=9000),
            "big/a.py": "x = 1\n" * 3000,
            "tests/test_a.py": "y = 1\n" * 5000,
        }
    )
    cfg = load_config(root)
    result = measure(root, cfg)
    assert result.module_source_lines["big"] == 3000
    assert result.module_lines["big"] == 8000
    (finding,) = ceiling_findings(root, cfg, result.module_source_lines, NOW)
    assert (finding.severity, "3000 source lines" in finding.detail) == ("warn", True)


@pytest.mark.parametrize("stamp", ["2026-11-24", '"2026-11-24"'])
@pytest.mark.parametrize("lines", [3000, 5000])
@pytest.mark.parametrize(
    "expires", ["", ", expires = 2026-12-01", ', expires = "2026-12-02"']
)
def test_signoff_with_date_and_reason_passes(
    tmp_path: Path, stamp: str, lines: int, expires: str
) -> None:
    write(
        tmp_path,
        f'ceiling_signoff = {{ date = {stamp}, reason = "{REASON}"{expires} }}\n',
    )
    assert judge(tmp_path, lines) == []


SIGNED = f'{{ date = 2026-11-24, reason = "{REASON}"'


@pytest.mark.parametrize(
    ("signoff", "named"),
    [
        ("{ date = 2026-11-24 }", "reason"),
        ('{ date = 2026-11-24, reason = "too short here" }', "5 words"),
        (f'{{ reason = "{REASON}" }}', "date"),
        (f'{{ date = "last week", reason = "{REASON}" }}', "YYYY-MM-DD"),
        (SIGNED + ", expires = 2026-11-30 }", "expired on 2026-11-30"),
        (SIGNED + ", expires = 2026-11-30T09:00:00 }", "expired on 2026-11-30"),
        (SIGNED + ', expires = "someday" }', "expires"),
    ],
)
def test_signoff_missing_reason_or_short_reason_fails(
    tmp_path: Path, signoff: str, named: str
) -> None:
    write(tmp_path, f"ceiling_signoff = {signoff}\n")
    (finding,) = judge(tmp_path, 4500)
    assert (finding.kind, finding.severity) == ("module-ceiling", "fail")
    assert named in finding.detail
    assert "4500 source lines" in finding.detail


def test_unassigned_is_not_judged(tmp_path: Path) -> None:
    write(tmp_path)
    assert judge(tmp_path, 9999, "unassigned") == []


def test_unreadable_config_gives_no_signoffs(tmp_path: Path) -> None:
    write(tmp_path, f'ceiling_signoff = {{ date = 2026-11-24, reason = "{REASON}" }}\n')
    cfg = load_config(tmp_path)
    (tmp_path / "agent-practice-sprawl.toml").write_text(
        "not = [valid", encoding="utf-8"
    )
    (finding,) = ceiling_findings(tmp_path, cfg, {"big": 4001}, NOW)
    assert finding.kind == "module-ceiling"
