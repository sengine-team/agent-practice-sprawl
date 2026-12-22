"""The ``plan-reconcile`` subcommand: JSON shape and its four exit codes."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.planfit.command import add_arguments, cli_main
from planfit_repo import Repo, module

if TYPE_CHECKING:
    from collections.abc import Sequence

SHIM = Path(__file__).resolve().parents[2] / "scripts" / "agent-practice-sprawl"

TOML = '[growth]\nsource = ["**"]\n' + module("app", '"src/app/**"')
PLAN = """# P

## Units

| id | title | modules | depends_on | skeleton | check | config_writes |
| --- | --- | --- | --- | --- | --- | --- |
| U1 | t | app | | | `just test` | |

## Complexity budget

| Item | Budget | Planned | Over by | Reason |
| --- | --- | --- | --- | --- |
| New modules or packages | 6 | 0 | 0 | r |
| New external services or daemons | 0 | 0 | 0 | r |
| New protocols or wire formats | 0 | 0 | 0 | r |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | r |
| New lines | 900 | {planned} | 0 | r |
"""


def _land(tmp_path: Path, planned: str) -> tuple[Repo, str, str]:
    repo = Repo(tmp_path)
    repo.write("agent-practice-sprawl.toml", TOML)
    repo.write("docs/plans/p.md", PLAN.format(planned=planned))
    repo.write("src/app/a.py", "x = 1\n")
    base = repo.commit()
    repo.write("src/app/a.py", "x = 1\ny = 2\nz = 3\n")
    return repo, base, repo.commit()


def _main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="plan-reconcile")
    add_arguments(parser)
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else 2
    return cli_main(args)


def _run(repo: Repo, *args: str) -> int:
    return _main(["--root", str(repo.root), *args])


def test_ok_prints_json_and_exits_0(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, base, head = _land(tmp_path, "2")
    assert _run(repo, "docs/plans/p.md", "--base", base, "--format", "json") == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out) == {"plan", "base", "head", "rows", "result"}
    assert (out["plan"], out["base"], out["head"], out["result"]) == (
        "docs/plans/p.md", base, head, "ok",
    )  # fmt: skip
    lines = next(r for r in out["rows"] if r["item"] == "new lines")
    assert lines == {
        "item": "new lines", "planned": 2, "limit": 2,
        "measured": 2, "state": "ok", "detail": "",
    }  # fmt: skip


def test_over_exits_1_and_text_names_the_row(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, base, _ = _land(tmp_path, "1")
    assert _run(repo, "docs/plans/p.md", "--base", base) == 1
    out = capsys.readouterr().out
    assert "over  new lines" in out
    assert out.rstrip().endswith("result: over")


def test_missing_base_exits_2(tmp_path: Path) -> None:
    repo, _, _ = _land(tmp_path, "2")
    assert _run(repo, "docs/plans/p.md") == 2


@pytest.mark.parametrize(
    ("plan", "base"), [("docs/plans/missing.md", None), ("docs/plans/p.md", "nope")]
)
def test_unreadable_plan_or_revision_exits_3(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], plan: str, base: str | None
) -> None:
    repo, good, _ = _land(tmp_path, "2")
    assert _run(repo, plan, "--base", base or good, "--format", "json") == 3
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert (out["result"], out["head"], out["rows"]) == ("unreadable", "HEAD", [])
    assert out["error"]
    assert captured.err.startswith("agent-practice-sprawl: plan-reconcile:")


def test_unreadable_figure_exits_3(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, base, _ = _land(tmp_path, "lots")
    assert _run(repo, "docs/plans/p.md", "--base", base) == 3
    out = capsys.readouterr().out
    assert "unreadable  new lines" in out
    assert out.rstrip().endswith("result: unreadable")


def test_head_not_checked_out_exits_3(tmp_path: Path) -> None:
    repo, base, _ = _land(tmp_path, "2")
    assert _run(repo, "docs/plans/p.md", "--base", base, "--head", base) == 3


def test_unreadable_working_file_exits_3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, base, _ = _land(tmp_path, "2")

    def denied(_self: Path) -> bytes:
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "read_bytes", denied)
    assert _run(repo, "docs/plans/p.md", "--base", base) == 3


def test_the_command_is_wired_with_its_exit_codes(tmp_path: Path) -> None:
    repo, base, _ = _land(tmp_path, "1")

    def code(*args: str) -> int:
        cmd = [str(SHIM), "plan-reconcile", "--root", str(repo.root), *args]
        return subprocess.run(cmd, capture_output=True, check=False).returncode

    assert code("docs/plans/p.md", "--base", base) == 1
    assert code("docs/plans/p.md") == 2
    assert code("docs/plans/missing.md", "--base", base) == 3
