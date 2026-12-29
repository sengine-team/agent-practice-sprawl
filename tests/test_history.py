from __future__ import annotations

import subprocess
import time
from dataclasses import replace
from typing import TYPE_CHECKING

from agent_practice_sprawl.config import Config, Module
from agent_practice_sprawl.config.model import Hygiene
from agent_practice_sprawl.readers.history import cochange_pairs, commit_file_sets
from agent_practice_sprawl.readers.tools import tool_deadline

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest


def make_cfg(*modules: Module) -> Config:
    return Config(
        mode="observe",
        source=("**",),
        tests=("**/test_*.py",),
        modules=modules,
        cyclomatic_limit=15,
        warn_lines=800,
        dup_min_lines=12,
        rejected=(),
        boundaries=(),
        hygiene=Hygiene(
            require_files=(), pytest_timeout=False, max_unpushed_commits=None
        ),
        generated=("**/gen_*.py",),
        vendor=("vendor/**",),
    )


def module(name: str, *paths: str) -> Module:
    return Module(name=name, paths=paths, budget_lines=0, reason="test")


CFG = make_cfg(module("a", "a/**"), module("b", "b/**"))


def commit(root: Path, files: dict[str, str], message: str) -> None:
    for rel, text in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-q", "--allow-empty", "-m", message],
        cwd=root,
        check=True,
        capture_output=True,
    )


def history(
    git_repo: Callable[[dict[str, str]], Path],
    together: list[str],
    count: int = 25,
    shared: int = 6,
) -> Path:
    """Make ``count`` commits more; the first ``shared`` touch every ``together``."""
    root = git_repo({})
    for index in range(count):
        files = dict.fromkeys(together, f"{index}\n") if index < shared else {}
        files[f"noise/n{index}.txt"] = "x\n"
        commit(root, files, f"c{index}")
    return root


def test_pair_across_modules_found(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = history(git_repo, ["a/x.py", "b/y.py"])
    commits = commit_file_sets(root)
    assert commits is not None
    assert cochange_pairs(commits, CFG) == [("a/x.py", "b/y.py", 6, 1.0)]


def test_pair_in_same_module_ignored(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = history(git_repo, ["a/x.py", "a/z.py"])
    commits = commit_file_sets(root)
    assert commits is not None
    assert cochange_pairs(commits, CFG) == []


def test_big_commit_skipped(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = git_repo({})
    for index in range(25):
        files = {f"a/f{index}_{n}.py": "x\n" for n in range(31)}
        files["b/y.py"] = f"{index}\n"
        commit(root, files, f"big{index}")
    commits = commit_file_sets(root)
    assert commits == []


def test_under_twenty_commits_returns_none(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = history(git_repo, ["a/x.py", "b/y.py"], count=10)
    assert commit_file_sets(root) is None


def test_big_commits_still_count_toward_twenty(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({})
    for index in range(20):
        commit(root, {f"a/f{index}_{n}.py": "x\n" for n in range(31)}, f"big{index}")
    assert commit_file_sets(root) == []


def test_shallow_clone_returns_none(
    git_repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    root = history(git_repo, ["a/x.py", "b/y.py"])
    clone = tmp_path / "shallow"
    subprocess.run(
        ["git", "clone", "-q", "--depth", "1", f"file://{root}", str(clone)],
        check=True,
        capture_output=True,
    )
    assert commit_file_sets(clone) is None
    assert commit_file_sets(root) is not None


def test_not_a_repo_returns_none(tmp_path: Path) -> None:
    assert commit_file_sets(tmp_path) is None


def test_non_ascii_names_are_plain(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = history(git_repo, ["a/\u00e9.py", "b/y.py"])
    commits = commit_file_sets(root)
    assert commits is not None
    assert ("a/\u00e9.py", "b/y.py", 6, 1.0) in cochange_pairs(commits, CFG)


def test_thresholds() -> None:
    both = frozenset({"a/x.py", "b/y.py"})
    commits = [both] * 5 + [frozenset({"a/x.py"})] * 5
    pairs = cochange_pairs(commits, CFG)
    assert [p[:3] for p in pairs] == [("a/x.py", "b/y.py", 5)]
    assert abs(pairs[0][3] - 5 / 7.5) < 1e-9
    assert cochange_pairs(commits[1:], CFG) == []
    weak = [both] * 5 + [frozenset({"a/x.py"})] * 30
    assert cochange_pairs(weak, CFG) == []


def test_excluded_files_and_ordering() -> None:
    cfg = replace(CFG, modules=(*CFG.modules, module("c", "c/**")))
    strong = frozenset({"a/x.py", "b/y.py"})
    weaker = frozenset({"a/x.py", "c/z.py"})
    noisy = [
        frozenset({"a/x.py", "b/gen_g.py", "vendor/v.py", "b/test_t.py", "u/u.py"})
    ] * 6
    commits = [strong] * 6 + [weaker] * 6 + noisy
    pairs = cochange_pairs(commits, cfg)
    assert [(p[0], p[1], p[2]) for p in pairs] == [
        ("a/x.py", "b/y.py", 6),
        ("a/x.py", "c/z.py", 6),
        ("a/x.py", "u/u.py", 6),
    ]
    assert cochange_pairs(list(reversed(commits)), cfg) == pairs


def test_two_unassigned_files_never_pair() -> None:
    commits = [frozenset({"u/u.py", "v/v.py"})] * 6
    assert cochange_pairs(commits, CFG) == []


def test_exhausted_deadline_returns_none(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = history(git_repo, ["a/x.py", "b/y.py"])
    with tool_deadline(time.monotonic() - 1):
        assert commit_file_sets(root) is None


def test_missing_git_returns_none(
    git_repo: Callable[[dict[str, str]], Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = history(git_repo, ["a/x.py", "b/y.py"])
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    assert commit_file_sets(root) is None
