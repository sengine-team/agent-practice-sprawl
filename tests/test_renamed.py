"""The old growth-check names still work for a while, each with a note (decision 42)."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agentic_sprawl import renamed
from agentic_sprawl.baseline import Baseline, load_baseline, save_baseline
from agentic_sprawl.cli import main as cli_main
from agentic_sprawl.compare import config_changes
from agentic_sprawl.config import load_config
from agentic_sprawl.hook import handle, state_dir, tree_hash
from agentic_sprawl.portfolio.command import (
    default_config,
    default_history,
    default_state,
)
from agentic_sprawl.portfolio.scan import head_agentic_sprawl_toml

if TYPE_CHECKING:
    from collections.abc import Callable

PLUGIN = Path(__file__).resolve().parents[1]
CONFIG = '[growth]\nmode = "observe"\n'
type GitRepo = Callable[[dict[str, str]], Path]


@pytest.fixture(autouse=True)
def fresh_notes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test sees its notes, and keeps its state and config under tmp_path."""
    renamed.note.cache_clear()
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.mark.parametrize("old_name", ["sprawl.toml", "growth.toml"])
def test_old_config_is_read_with_a_note(
    old_name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / old_name).write_text('[growth]\nmode = "enforce"\n')
    assert load_config(tmp_path).mode == "enforce"
    err = capsys.readouterr().err
    assert f"{old_name} is the old name; reading it. Rename it to" in err
    assert "agentic-sprawl.toml" in err


def test_new_config_wins_when_both_exist(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "growth.toml").write_text('[growth]\nmode = "enforce"\n')
    (tmp_path / "agentic-sprawl.toml").write_text(CONFIG)
    assert load_config(tmp_path).mode == "observe"
    err = capsys.readouterr().err
    assert "both" in err
    assert "Remove" in err


def test_new_config_alone_gives_no_note(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "agentic-sprawl.toml").write_text(CONFIG)
    assert load_config(tmp_path).mode == "observe"
    assert capsys.readouterr().err == ""


def test_note_is_written_once(capsys: pytest.CaptureFixture[str]) -> None:
    renamed.note("same words")
    renamed.note("same words")
    assert capsys.readouterr().err == "agentic-sprawl: same words\n"


def test_old_baseline_is_read_and_the_new_one_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    save_baseline(tmp_path, Baseline(sections={"functions": {}}))
    (tmp_path / ".agentic-sprawl").rename(tmp_path / ".growth")
    assert "functions" in load_baseline(tmp_path).sections
    assert ".growth is the old name" in capsys.readouterr().err
    save_baseline(tmp_path, Baseline(sections={"clones": {}}))
    assert (tmp_path / ".agentic-sprawl" / "baseline.json").is_file()
    assert "clones" in load_baseline(tmp_path).sections
    assert "both" in capsys.readouterr().err


def test_init_refuses_when_the_old_config_exists(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo({"growth.toml": CONFIG, "a.py": "x = 1\n"})
    assert cli_main(["init", "--root", str(root)]) == 2
    assert "growth.toml already exists" in capsys.readouterr().err
    assert not (root / "agentic-sprawl.toml").exists()


@pytest.mark.parametrize("old_name", ["sprawl.toml", "growth.toml"])
def test_config_changes_compare_with_the_old_config_at_head(
    old_name: str, git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo({old_name: CONFIG})
    _git(root, "mv", old_name, "agentic-sprawl.toml")
    path = root / "agentic-sprawl.toml"
    path.write_text(path.read_text().replace('"observe"', '"enforce"'))
    [change] = config_changes(root)
    assert change.identity == "growth.mode"
    assert change.detail == '"observe" -> "enforce"'
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("old_name", ["sprawl.toml", "growth.toml"])
def test_portfolio_reads_a_scanned_repos_old_config(
    old_name: str, git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo({old_name: CONFIG})
    assert head_agentic_sprawl_toml(root) == CONFIG
    assert f"{root}: {old_name} is the old name" in capsys.readouterr().err


def test_portfolio_prefers_new_config_at_head(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo({"growth.toml": "old = 1\n", "agentic-sprawl.toml": CONFIG})
    assert head_agentic_sprawl_toml(root) == CONFIG
    err = capsys.readouterr().err
    assert (
        f"{root}: both agentic-sprawl.toml and growth.toml exist; using agentic-sprawl.toml"
        in err
    )


def test_new_config_and_state_folders_win_when_both_exist(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for app in ("agentic-sprawl", "growth-checks"):
        config = tmp_path / "config" / app / "portfolio.toml"
        config.parent.mkdir(parents=True)
        config.write_text("")
        (tmp_path / "state" / app / "portfolio").mkdir(parents=True)
    assert default_config() == tmp_path / "config" / "agentic-sprawl" / "portfolio.toml"
    assert default_history() == tmp_path / "state" / "agentic-sprawl" / "portfolio"
    err = capsys.readouterr().err
    assert err.count("both ") == 2
    assert "growth-checks/portfolio.toml exist; using" in err
    assert "growth-checks/portfolio exist; using" in err


def test_new_marker_wins_when_both_exist(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in (renamed.MARKER, renamed.FORMER_MARKER):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    assert renamed.marker_file(tmp_path) == tmp_path / renamed.MARKER
    err = capsys.readouterr().err
    assert "growth-checks-gate.local exist; using" in err
    assert err.startswith("agentic-sprawl: both ")


def test_portfolio_config_and_history_fall_back_to_old_folders(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old_config = tmp_path / "config" / "growth-checks" / "portfolio.toml"
    old_config.parent.mkdir(parents=True)
    old_config.write_text("")
    old_history = tmp_path / "state" / "growth-checks" / "portfolio"
    old_history.mkdir(parents=True)
    assert default_config() == old_config
    assert default_history() == old_history
    assert default_state() == tmp_path / "state" / "agentic-sprawl" / "portfolio"
    err = capsys.readouterr().err
    assert "portfolio.toml is the old name" in err
    assert "growth-checks/portfolio is the old name" in err


def test_old_env_name_is_read_with_a_note(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("AGENTIC_SPRAWL_HOOK_TIMEOUT", raising=False)
    monkeypatch.setenv("GROWTH_CHECKS_HOOK_TIMEOUT", "7")
    monkeypatch.delenv("AGENTIC_SPRAWL_OSV_SCANNER", raising=False)
    monkeypatch.setenv("GROWTH_CHECK_OSV_SCANNER", "osv-old")
    assert renamed.env("AGENTIC_SPRAWL_HOOK_TIMEOUT") == "7"
    assert renamed.env("AGENTIC_SPRAWL_OSV_SCANNER") == "osv-old"
    err = capsys.readouterr().err
    assert "$GROWTH_CHECKS_HOOK_TIMEOUT is the old name" in err
    assert "Rename it to $AGENTIC_SPRAWL_OSV_SCANNER" in err


def test_new_env_name_wins(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AGENTIC_SPRAWL_OSV_SCANNER", "osv-new")
    monkeypatch.setenv("GROWTH_CHECK_OSV_SCANNER", "osv-old")
    assert renamed.env("AGENTIC_SPRAWL_OSV_SCANNER") == "osv-new"
    assert renamed.env("HOME") != ""
    assert capsys.readouterr().err == (
        "agentic-sprawl: both $AGENTIC_SPRAWL_OSV_SCANNER and $GROWTH_CHECK_OSV_SCANNER are set;"
        " using $AGENTIC_SPRAWL_OSV_SCANNER.\n"
    )


def _opt_in_old(root: Path) -> None:
    marker = root / renamed.FORMER_MARKER
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("")
    with (root / ".git" / "info" / "exclude").open("a", encoding="utf-8") as fh:
        fh.write(f"{renamed.FORMER_MARKER}\n")


def test_hook_honours_the_old_marker_and_old_state(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo({"a.py": "x = 1\n"})
    _opt_in_old(root)
    old_state = state_dir(root, reading=True)
    assert old_state == state_dir(root)
    folder = old_state.parent.parent / "growth-checks" / old_state.name
    folder.mkdir(parents=True)
    state = {"last_tree_hash": tree_hash(root), "blocks": {}}
    (folder / "state.json").write_text(json.dumps(state))
    assert handle({"cwd": str(root)}, "claude", time.time()) == (0, "")
    err = capsys.readouterr().err
    assert "growth-checks-gate.local is the old name" in err
    assert f"growth-checks/{folder.name} is the old name" in err


def test_hook_writes_new_state_after_reading_old_state(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    recipe = (
        'agentic-sprawl *ARGS:\n    @echo \'{"findings": [], "measurement": {}}\'\n'
    )
    root = git_repo({"justfile": recipe, "agentic-sprawl.toml": CONFIG})
    _opt_in_old(root)
    new = state_dir(root)
    old = new.parent.parent / "growth-checks" / new.name
    old.mkdir(parents=True)
    (old / "state.json").write_text(json.dumps({"last_tree_hash": "stale"}))
    assert handle({"cwd": str(root)}, "claude", time.time()) == (0, "")
    assert (new / "reports.jsonl").is_file()
    saved = json.loads((new / "state.json").read_text(encoding="utf-8"))
    assert saved["last_tree_hash"] == tree_hash(root)
    assert sorted(p.name for p in old.iterdir()) == ["state.json"]
    assert "growth-checks" not in str(new)
    assert f"growth-checks/{new.name} is the old name" in capsys.readouterr().err


def test_hook_refuses_a_tracked_old_marker(git_repo: GitRepo) -> None:
    root = git_repo({renamed.FORMER_MARKER: "", "a.py": "x = 1\n"})
    code, out = handle({"cwd": str(root)}, "claude", time.time())
    assert code == 0
    assert "refusing tracked opt-in marker" in out


def test_hook_runs_an_old_growth_recipe_with_a_note(
    git_repo: GitRepo, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    args_file = tmp_path / "recipe-args.txt"
    recipe = (
        "growth *ARGS:\n"
        f"    @echo '{{{{ARGS}}}}' > {args_file}\n"
        """    @echo '{"findings": [], "measurement": {}}'\n"""
    )
    root = git_repo({"justfile": recipe, "agentic-sprawl.toml": CONFIG})
    _opt_in_old(root)
    assert handle({"cwd": str(root)}, "claude", time.time()) == (0, "")
    assert args_file.read_text(encoding="utf-8").strip() == "--format json"
    report = (state_dir(root) / "reports.jsonl").read_text(encoding="utf-8")
    assert json.loads(report.splitlines()[-1])["runner"] == "just growth"
    assert "growth is the old name; reading it. Rename it to agentic-sprawl." in (
        capsys.readouterr().err
    )


def test_growth_check_alias_runs_sprawl_with_a_note() -> None:
    done = subprocess.run(
        [str(PLUGIN / "scripts" / "growth-check"), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0
    assert done.stdout.startswith("usage: agentic-sprawl")
    [line] = done.stderr.splitlines()
    assert line.startswith("growth-check: renamed to agentic-sprawl; run ")
    assert line.endswith("/scripts/agentic-sprawl instead")
