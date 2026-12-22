"""The test-select subcommand reads git diff and prints the selector report."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

SHIM = Path(__file__).resolve().parents[2] / "scripts" / "agent-practice-sprawl"

TOML = """\
[growth]
[[module]]
name = "core"
paths = ["src/core/**"]
budget_lines = 10
reason = "r"
tests = ["tests/core/**"]
consumers = []
"""


def _run(
    root: Path | None, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    command = [str(SHIM), "test-select"]
    if root is not None:
        command += ["--root", str(root)]
    command += args
    return subprocess.run(command, check=False, capture_output=True, text=True, env=env)


def test_prints_globs_for_a_worktree_change(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML, "src/core/a.py": "x = 1\n"})
    (root / "src/core/a.py").write_text("x = 2\n", encoding="utf-8")
    done = _run(root, "--base", "HEAD", "--format", "json")
    assert done.returncode == 0, done.stderr
    payload = json.loads(done.stdout)
    assert payload["mode"] == "selected"
    assert payload["tests"] == ["tests/core/**"]
    assert payload["modules"] == ["core"]


def test_changed_manifest_prints_full(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML, "src/core/a.py": "x = 1\n"})
    (root / "agent-practice-sprawl.toml").write_text(TOML + "\n", encoding="utf-8")
    done = _run(root, "--base", "HEAD")
    assert done.returncode == 0, done.stderr
    assert done.stdout == "full\nchanged agent-practice-sprawl.toml\n"


def test_unknown_base_is_an_error(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML, "src/core/a.py": "x = 1\n"})
    done = _run(root, "--base", "no-such-rev")
    assert done.returncode == 2
    assert "test-select:" in done.stderr


def test_inherited_git_dir_does_not_replace_the_root(
    git_repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML, "src/core/a.py": "x = 1\n"})
    (root / "src/core/a.py").write_text("x = 2\n", encoding="utf-8")
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=other, check=True, capture_output=True)
    env = os.environ.copy()
    env["GIT_DIR"] = str(other / ".git")
    done = _run(root, "--base", "HEAD", "--format", "json", env=env)
    assert done.returncode == 0, done.stderr
    payload = json.loads(done.stdout)
    assert payload["modules"] == ["core"]


def test_missing_base_is_usage() -> None:
    done = _run(None)
    assert done.returncode == 2
    assert "required" in done.stderr.lower()


def test_real_diff_includes_both_rename_paths_and_untracked_tests(
    git_repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    manifest = (
        TOML.replace("consumers = []", 'consumers = ["api"]')
        + """
[[module]]
name = "api"
paths = ["src/api/**"]
budget_lines = 10
reason = "r"
tests = ["tests/api/**"]
consumers = []
"""
    )
    root = git_repo(
        {
            "agent-practice-sprawl.toml": manifest,
            "src/core/a.py": "pass\n",
            "tests/core/test_a.py": "pass\n",
            "tests/api/test_b.py": "pass\n",
        }
    )
    (root / "src/api").mkdir()
    (root / "src/core/a.py").rename(root / "src/api/b.py")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    (root / "tests/core/test_new file.py").write_text("pass\n")
    env = {**os.environ, "XDG_STATE_HOME": str(tmp_path / "state")}
    args = ("--base", "HEAD", "--format", "pytest", "--record-selection")
    done = _run(root, *args, env=env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "./tests/api/test_b.py",
        "./tests/core/test_a.py",
        "./tests/core/test_new file.py",
    ]
    (root / "unmapped.txt").write_text("x")
    fallback = _run(root, *args, env=env)
    assert not fallback.stdout
    assert "unmapped" in fallback.stderr
    log = next((tmp_path / "state").rglob("*.jsonl"))
    assert [json.loads(line)["selected"] for line in log.read_text().splitlines()] == [
        True,
        False,
    ]


def test_no_tests_needed_is_not_counted_as_a_selective_run(
    git_repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    toml = TOML.replace("[growth]", '[growth]\nuntested = ["*.md"]')
    root = git_repo({"agent-practice-sprawl.toml": toml})
    (root / "a.md").write_text("x", encoding="utf-8")
    env = {**os.environ, "XDG_STATE_HOME": str(tmp_path / "state")}
    args = ("--base", "HEAD", "--format", "pytest", "--record-selection")
    assert _run(root, *args, env=env).stdout == "none\n"
    assert not list((tmp_path / "state").rglob("*.jsonl"))


def test_missing_glob_cannot_partially_select(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo(
        {
            "agent-practice-sprawl.toml": TOML.replace(
                '"tests/core/**"', '"tests/core/**", "tests/missing/**"'
            ),
            "src/core/a.py": "x\n",
            "tests/core/test_a.py": "pass\n",
        }
    )
    (root / "src/core/new.py").write_text("pass\n")
    done = _run(root, "--base", "HEAD", "--format", "pytest")
    assert done.returncode == 0
    assert not done.stdout
    assert "no file matches" in done.stderr
