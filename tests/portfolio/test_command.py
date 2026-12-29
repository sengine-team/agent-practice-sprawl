"""Tests for the ``agent-practice-sprawl portfolio`` command."""

from __future__ import annotations

import json
import os
import subprocess
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.portfolio import command as command_module
from agent_practice_sprawl.portfolio.command import lookback_start, run_portfolio
from agent_practice_sprawl.portfolio.head_configs import head_agent_practice_sprawl_toml
from agent_practice_sprawl.portfolio.snapshot import (
    load_snapshots_since,
    write_snapshot,
)
from agent_practice_sprawl.readers.tool_result import ToolResult
from test_clones import BLOCK

if TYPE_CHECKING:
    from pathlib import Path

AGENT_PRACTICE_SPRAWL_TOML = '[growth]\nsource = ["**"]\ntests = ["tests/**"]\n'


def commit_repo(path: Path, files: dict[str, str]) -> None:
    """A repo committed now, so it counts as active today."""
    path.mkdir(parents=True)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    for name, text in files.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text, encoding="utf-8")
    for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-qm", "a")):
        subprocess.run(["git", *args], cwd=path, env=env, check=True)


def fingerprint(repo: Path) -> tuple[str, list[str]]:
    status = subprocess.run(
        ["git", "status", "--porcelain", "--ignored"],
        cwd=repo,
        text=True,
        check=True,
        capture_output=True,
    ).stdout
    files = sorted(
        str(path.relative_to(repo))
        for path in repo.rglob("*")
        if ".git" not in path.relative_to(repo).parts
    )
    return status, files


@pytest.fixture
def xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    config = tmp_path / "config"
    state = tmp_path / "state"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_GIT_SIZER", "agent-practice-sprawl-test-no-git-sizer"
    )
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_SCANCODE", "agent-practice-sprawl-test-no-scancode"
    )
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_OSV_SCANNER", "agent-practice-sprawl-test-no-osv"
    )
    return config, state / "agent-practice-sprawl" / "portfolio"


@pytest.mark.skipif(
    os.name != "posix", reason="portfolio file locking needs POSIX fcntl"
)
@pytest.mark.slow
@pytest.mark.timeout(300)
def test_portfolio_writes_report_and_leaves_repos_alone(
    tmp_path: Path, xdg: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    config, state = xdg
    src = tmp_path / "src"
    for name in ("alpha", "beta", "gamma"):
        files = {"lib/shared.py": BLOCK, f"{name}.py": f"n = '{name}'\n"}
        if name == "alpha":
            files["agent-practice-sprawl.toml"] = AGENT_PRACTICE_SPRAWL_TOML
        commit_repo(src / name, files)
    (src / "alpha" / "scratch.txt").write_text("untracked\n", encoding="utf-8")
    (config / "agent-practice-sprawl").mkdir(parents=True)
    (config / "agent-practice-sprawl" / "portfolio.toml").write_text(
        f'roots = ["{src}"]\n', encoding="utf-8"
    )
    repos = [src / name for name in ("alpha", "beta", "gamma")]
    before = [fingerprint(repo) for repo in repos]
    today = datetime.now(UTC).date().isoformat()

    assert main(["portfolio", "--format", "json"]) == 0

    assert [fingerprint(repo) for repo in repos] == before
    printed = json.loads(capsys.readouterr().out)
    assert printed["date"] == today
    assert sorted(state.iterdir()) == sorted(
        state / name
        for name in (
            f"{today}.json",
            f"{today}.md",
            "latest.json",
            "latest.md",
            ".lock",
        )
    )
    assert (state / "latest.md").resolve() == state / f"{today}.md"
    assert (state / "latest.json").resolve() == state / f"{today}.json"
    stored = json.loads((state / f"{today}.json").read_text(encoding="utf-8"))
    assert stored == printed
    assert [g["repos"] for g in stored["clone_groups"]] == [["alpha", "beta", "gamma"]]
    assert {"total", "jscpd", "git-sizer"} <= set(stored["timings"])
    report = (state / f"{today}.md").read_text(encoding="utf-8")
    assert report.index("## Proposals") < report.index("## Watching")
    assert "watching (1 of 4 weeks)" in report
    assert "git-sizer" in report.split("## Tool unavailable")[1]
    [row] = stored["scorecard"]
    assert (row["repo"], row["mode"], row["seeded_debt_delta"]) == (
        "alpha",
        "observe",
        None,
    )
    assert row["unavailable_sources"] == []
    assert "error" not in row
    assert "| alpha | observe |" in report.split("## Scorecard")[1]


def test_portfolio_without_config_exits_2(
    xdg: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["portfolio"]) == 2
    assert "portfolio.toml" in capsys.readouterr().err
    _, state = xdg
    assert not state.exists()


def test_portfolio_bad_date_exits_2(
    tmp_path: Path, xdg: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "portfolio.toml"
    config.write_text(f'roots = ["{tmp_path}"]\n', encoding="utf-8")
    assert main(["portfolio", "--config", str(config), "--date", "23/11"]) == 2
    assert "YYYY-MM-DD" in capsys.readouterr().err
    _, state = xdg
    assert not state.exists()


def empty_config(tmp_path: Path) -> Path:
    (tmp_path / "roots").mkdir()
    config = tmp_path / "portfolio.toml"
    config.write_text(f'roots = ["{tmp_path / "roots"}"]\n', encoding="utf-8")
    return config


def farms(state: Path) -> list[str]:
    return sorted(p.name for p in state.iterdir() if p.name.startswith(".farm-"))


@pytest.mark.skipif(
    os.name != "posix", reason="portfolio file locking needs POSIX fcntl"
)
def test_failed_scan_propagates_and_removes_the_farm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise RuntimeError("scan broke")

    monkeypatch.setattr(command_module, "scan", explode)
    state = tmp_path / "state"
    with pytest.raises(RuntimeError, match="scan broke"):
        run_portfolio(
            config=empty_config(tmp_path), state=state, day=date(2026, 11, 23)
        )
    assert farms(state) == []


@pytest.mark.skipif(
    os.name != "posix", reason="portfolio file locking needs POSIX fcntl"
)
def test_leftover_farms_removed_at_start(tmp_path: Path) -> None:
    state = tmp_path / "state"
    (state / ".farm-old" / "alpha").mkdir(parents=True)
    (state / ".farm-old" / "alpha" / "x.py").write_text("x = 1\n", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep\n", encoding="utf-8")
    (state / ".farm-link").symlink_to(outside, target_is_directory=True)
    (state / "notes").mkdir()
    run_portfolio(config=empty_config(tmp_path), state=state, day=date(2026, 11, 23))
    assert farms(state) == [".farm-link"]
    assert (outside / "keep.txt").is_file()
    assert (state / "notes").is_dir()


def test_head_agent_practice_sprawl_toml_tells_missing_from_failed(
    tmp_path: Path,
) -> None:
    with_toml = tmp_path / "with"
    commit_repo(with_toml, {"agent-practice-sprawl.toml": AGENT_PRACTICE_SPRAWL_TOML})
    without = tmp_path / "without"
    commit_repo(without, {"a.py": "x = 1\n"})
    plain = tmp_path / "plain"
    plain.mkdir()
    assert head_agent_practice_sprawl_toml(with_toml) == AGENT_PRACTICE_SPRAWL_TOML
    assert head_agent_practice_sprawl_toml(without) is None
    assert isinstance(head_agent_practice_sprawl_toml(plain), ToolResult)


def test_lookback_covers_weeks_not_files(tmp_path: Path) -> None:
    today = date(2026, 11, 26)
    start = lookback_start(today)
    assert start == date(2026, 8, 3)
    assert start.weekday() == 0
    state = tmp_path / "state"
    days = [today - timedelta(days=n) for n in range(40)]
    days += [date(2026, 8, 3), date(2026, 8, 2)]
    for day in days:
        write_snapshot(state, day.isoformat(), {"date": day.isoformat()})
    loaded = [s["date"] for s in load_snapshots_since(state, start)]
    assert len(loaded) == 41
    assert loaded[0] == "2026-11-26"
    assert loaded[-1] == "2026-08-03"


@pytest.mark.skipif(
    os.name != "posix", reason="portfolio file locking needs POSIX fcntl"
)
def test_second_run_while_locked_exits_2_and_keeps_farms(
    tmp_path: Path, xdg: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    import fcntl

    _, state = xdg
    (state / ".farm-busy").mkdir(parents=True)
    config = empty_config(tmp_path)
    with (state / ".lock").open("a", encoding="utf-8") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert main(["portfolio", "--config", str(config)]) == 2
    assert "another agent-practice-sprawl portfolio run" in capsys.readouterr().err
    assert farms(state) == [".farm-busy"]
    assert not list(state.glob("*.json"))


@pytest.mark.skipif(
    os.name != "posix", reason="portfolio file locking needs POSIX fcntl"
)
def test_lock_is_released_after_a_run(tmp_path: Path) -> None:
    import fcntl

    state = tmp_path / "state"
    config = empty_config(tmp_path)
    run_portfolio(config=config, state=state, day=date(2026, 11, 23))
    second = run_portfolio(config=config, state=state, day=date(2026, 11, 24))
    assert second.snapshot["date"] == "2026-11-24"
    with (state / ".lock").open("a", encoding="utf-8") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert held.tell() == 0


@pytest.mark.skipif(
    os.name != "posix", reason="portfolio file locking needs POSIX fcntl"
)
def test_cleanup_failure_keeps_the_scan_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise RuntimeError("scan broke")

    def refuse(path: object) -> None:
        raise OSError(f"cannot remove {path}")

    monkeypatch.setattr(command_module, "scan", explode)
    monkeypatch.setattr(command_module.shutil, "rmtree", refuse)
    with pytest.raises(RuntimeError, match="scan broke") as raised:
        run_portfolio(
            config=empty_config(tmp_path),
            state=tmp_path / "state",
            day=date(2026, 11, 23),
        )
    notes = getattr(raised.value, "__notes__", [])
    assert any("cannot remove" in note for note in notes)
