from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import load_baseline
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.commands import common
from agent_practice_sprawl.config import load_config

if TYPE_CHECKING:
    from collections.abc import Callable

    from agent_practice_sprawl.checks import measurement as measure_module
    from agent_practice_sprawl.config import Config

PLUGIN = Path(__file__).resolve().parents[1]
FAKE_TOOL = f"{sys.executable} {PLUGIN / 'tests' / 'fixtures' / 'fake_tool.py'}"
REASON = "the owner agreed this stays for now"
type GitRepo = Callable[[dict[str, str]], Path]


@pytest.fixture
def repo(git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repo with fake lizard and jscpd; grimp and depcruise never run in it."""
    root = git_repo(
        {"src/a.py": "x = 1\n" * 10, "top.py": "y = 2\n" * 3, "AGENTS.md": "# a\n"}
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(tmp_path / "lizard.csv"))
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_REPORT", str(tmp_path / "jscpd.json"))
    (tmp_path / "jscpd.json").write_text('{"duplicates": []}', encoding="utf-8")
    for name in ("GRIMP", "DEPCRUISE"):
        monkeypatch.setenv(f"AGENT_PRACTICE_SPRAWL_{name}", "/nonexistent")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", "true")
    (tmp_path / "lizard.csv").write_text("", encoding="utf-8")
    return root


def go(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_init_then_check_passes(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = go(capsys, "init", "--root", str(repo))
    assert code == 0
    assert "git add agent-practice-sprawl.toml .agent-practice-sprawl" in out
    assert (
        "commit agent-practice-sprawl.toml and .agent-practice-sprawl/ before the first check"
        in out
    )
    assert "agent-practice-sprawl *ARGS:\n" in out
    assert "agent-practice-sprawl check {{ARGS}}" in out
    assert "just agent-practice-sprawl" in out
    text = (repo / "agent-practice-sprawl.toml").read_text(encoding="utf-8")
    assert 'name = "src"' in text
    assert "budget_lines = 12" in text  # 10 lines + 15%
    assert "current size plus 15%" in text
    assert 'name = "unassigned"' in text
    assert "budget_lines = 4" in text  # 3 lines + 15%
    assert (repo / ".agent-practice-sprawl" / "baseline.json").is_file()
    code, out, _ = go(capsys, "check", "--root", str(repo))
    assert code == 0
    assert "0 fail" in out.splitlines()[-1]


def test_init_writes_tests_module_first(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "tests").mkdir()
    (repo / "tests" / "test_unmatched_a.py").write_text(
        "t = 1\n" * 20, encoding="utf-8"
    )
    assert go(capsys, "init", "--root", str(repo))[0] == 0
    cfg = load_config(repo)
    first = cfg.modules[0]
    assert first.name == "tests"
    assert first.paths == cfg.tests
    assert first.budget_lines == 23  # 20 lines + 15%
    assert [m.name for m in cfg.modules].count("tests") == 1
    _, out, _ = go(capsys, "check", "--root", str(repo))
    assert "module-budget" not in out
    (repo / "tests" / "test_unmatched_b.py").write_text("t = 1\n" * 4, encoding="utf-8")
    _, out, _ = go(capsys, "check", "--root", str(repo))
    assert "FAIL module-budget tests: 24 lines of budget 23" in out


def test_init_with_unavailable_source_writes_the_rest_then_check_seeds_it(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", "false")
    code, out, err = go(capsys, "init", "--root", str(repo))
    assert code == 0
    assert err == ""
    assert (
        "wrote agent-practice-sprawl.toml and .agent-practice-sprawl/baseline.json"
        in out
    )
    assert "source lizard (false: exit 1)" in out
    assert "was not seeded" in out
    assert "the first check that can run it seeds its sections" in out
    assert (repo / "agent-practice-sprawl.toml").is_file()
    baseline = load_baseline(repo)
    assert "functions" not in baseline.sections
    assert "clones" in baseline.sections
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", FAKE_TOOL)
    code, out, err = go(capsys, "check", "--update", "--root", str(repo))
    assert code == 0
    assert err == ""
    assert "baseline functions: seeded section" in out
    assert "functions" in load_baseline(repo).sections


def test_init_measures_before_writing_sprawl_toml(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[bool] = []

    def spy(
        root: Path, cfg: Config, full: bool = False, **_options: object
    ) -> measure_module.Measurement:
        seen.append((root / "agent-practice-sprawl.toml").exists())
        return real(root, cfg, full)

    real = common.measure
    monkeypatch.setattr(common, "measure", spy)
    assert go(capsys, "init", "--root", str(repo))[0] == 0
    assert seen == [False]


def test_init_writes_hygiene_checks(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert go(capsys, "init", "--root", str(repo))[0] == 0
    cfg = load_config(repo)
    assert cfg.hygiene.require_files == ("AGENTS.md",)
    assert cfg.hygiene.pytest_timeout is True
    assert cfg.hygiene.max_unpushed_commits == 30
    (repo / "AGENTS.md").unlink()
    _, out, _ = go(capsys, "check", "--root", str(repo))
    assert "FAIL hygiene missing AGENTS.md: hygiene item failed" in out


def test_root_defaults_to_current_folder(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(repo)
    assert go(capsys, "init")[0] == 0
    assert (repo / "agent-practice-sprawl.toml").is_file()
    assert go(capsys, "check")[0] == 0


def test_init_refuses_existing_config(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "agent-practice-sprawl.toml").write_text("[growth]\n", encoding="utf-8")
    code, _, err = go(capsys, "init", "--root", str(repo))
    assert code == 2
    assert "agent-practice-sprawl.toml" in err
    assert "Traceback" not in err


def test_unassigned_budget_catches_growth(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    (repo / "more.py").write_text("z = 1\n" * 2, encoding="utf-8")
    _, out, _ = go(capsys, "check", "--root", str(repo))
    assert "FAIL module-budget unassigned: 5 lines of budget 4" in out


def test_unscoped_init_catches_a_later_typescript_file(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    path = repo / "agent-practice-sprawl.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace('"observe"', '"enforce"'),
        encoding="utf-8",
    )
    (repo / "ui").mkdir()
    (repo / "ui" / "main.ts").write_text(
        "export const n = 1;\n" * 100, encoding="utf-8"
    )
    code, out, _ = go(capsys, "check", "--no-update", "--root", str(repo))
    assert code == 1
    assert "FAIL module-budget unassigned: 103 lines of budget 4" in out


def test_accept_explains_how_to_recover_from_a_module_budget(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    code, _, err = go(
        capsys,
        "accept",
        "module-budget",
        "src",
        "--reason",
        REASON,
        "--root",
        str(repo),
    )
    assert code == 2
    assert "[[module]].budget_lines" in err
    assert "simplify the change or review and raise" in err
    assert "agent-practice-sprawl check --no-update" in err
    assert "docs/configuration.md#module-budgets-and-ceilings" in err


def test_init_recipe_runs_from_another_path(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    if not shutil.which("just"):
        pytest.skip("just is not installed")
    _, out, _ = go(capsys, "init", "--root", str(repo))
    recipe = out.split("justfile:\n\n", 1)[1].split("\n\n", 1)[0]
    assert str(PLUGIN) not in recipe
    (repo / "justfile").write_text(recipe, encoding="utf-8")
    relocated = tmp_path / "relocated-bin"
    relocated.mkdir()
    (relocated / "agent-practice-sprawl").symlink_to(
        PLUGIN / "scripts" / "agent-practice-sprawl"
    )
    env = {**os.environ, "PATH": f"{relocated}:{os.environ['PATH']}"}
    done = subprocess.run(
        ["just", "agent-practice-sprawl", "--no-update"],
        cwd=repo,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
