from __future__ import annotations

import glob
import subprocess
import time
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.config import Config, Module
from agent_practice_sprawl.config.model import Hygiene
from agent_practice_sprawl.files import matches, tracked_files
from agent_practice_sprawl.lines import (
    count_lines,
    large_files,
    module_lines,
    module_of,
    module_of_test,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def make_cfg(
    *,
    source: tuple[str, ...] = ("**",),
    tests: tuple[str, ...] = (),
    modules: tuple[Module, ...] = (),
) -> Config:
    return Config(
        mode="observe",
        source=source,
        tests=tests,
        modules=modules,
        cyclomatic_limit=15,
        warn_lines=800,
        dup_min_lines=12,
        rejected=(),
        boundaries=(),
        hygiene=Hygiene(
            require_files=(), pytest_timeout=False, max_unpushed_commits=None
        ),
    )


def module(name: str, *paths: str, tests: tuple[str, ...] = ()) -> Module:
    return Module(name=name, paths=paths, budget_lines=0, reason="test", tests=tests)


def test_counts_non_blank_lines(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"a.py": "x\n\n y\n"})
    assert count_lines(root, ["a.py"]) == {"a.py": 2}


def count_translations(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record each glob that is translated to a regular expression."""
    seen: list[str] = []
    translate = glob.translate

    def record(
        pattern: str, *, recursive: bool, include_hidden: bool, seps: str
    ) -> str:
        seen.append(pattern)
        return translate(
            pattern, recursive=recursive, include_hidden=include_hidden, seps=seps
        )

    monkeypatch.setattr(glob, "translate", record)
    return seen


def test_first_matching_module_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = make_cfg(modules=(module("a", "a/**"), module("rest", "**")))
    assert module_of(cfg, "a/x.py") == "a"
    assert module_of(cfg, "b/x.py") == "rest"
    many = make_cfg(modules=tuple(module(f"m{i}", f"wins{i}/**") for i in range(600)))
    paths = tuple(f"other/{i}/file.py" for i in range(200))
    translated = count_translations(monkeypatch)
    started = time.perf_counter()
    assert all(module_of(many, path) == "unassigned" for path in paths)
    first = time.perf_counter() - started
    started = time.perf_counter()
    assert all(module_of(many, path) == "unassigned" for path in paths)
    second = time.perf_counter() - started
    assert first < 3.0
    assert second < 1.0
    assert translated == [f"wins{i}/**" for i in range(600)]


def test_tests_globs_excluded(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = git_repo({"src/a.py": "x\n", "tests/test_a.py": "y\n"})
    cfg = make_cfg(tests=("tests/**",))
    assert tracked_files(root, cfg) == ["src/a.py"]
    assert tracked_files(root, cfg, include_tests=True) == ["tests/test_a.py"]


def test_path_with_space_and_unicode(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"src/é x.py": "x\n"})
    paths = tracked_files(root, make_cfg())
    assert paths == ["src/é x.py"]
    assert count_lines(root, paths) == {"src/é x.py": 1}


def test_untracked_new_file_counted(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"a.py": "x\n"})
    (root / "new.py").write_text("y\n", encoding="utf-8")
    assert tracked_files(root, make_cfg()) == ["a.py", "new.py"]


def test_ignored_file_skipped(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = git_repo({".gitignore": "skip.py\n", "a.py": "x\n"})
    (root / "skip.py").write_text("y\n", encoding="utf-8")
    assert tracked_files(root, make_cfg()) == [".gitignore", "a.py"]


def test_deleted_but_indexed_file_skipped(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"a.py": "x\n", "gone.py": "y\n"})
    (root / "gone.py").unlink()
    assert tracked_files(root, make_cfg()) == ["a.py"]


def test_file_outside_modules_goes_to_unassigned() -> None:
    cfg = make_cfg(modules=(module("a", "a/**"), module("empty", "z/**")))
    result = module_lines(cfg, {"a/x.py": 3, "other/y.py": 4})
    assert result == {"a": 3, "empty": 0, "unassigned": 4}


def test_binary_counts_zero(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = git_repo({})
    (root / "b.bin").write_bytes(b"ab\x00\ncd\nef\n")
    assert count_lines(root, ["b.bin"]) == {"b.bin": 0}


def test_matches_and_large_files(monkeypatch: pytest.MonkeyPatch) -> None:
    assert matches("a/b/c.py", ("a/**",))
    assert not matches("a/b/c.py", ("b/**",))
    assert large_files({"a": 11, "b": 10, "c": 5}, 10) == {"a": 11}
    cases = (
        ("a/b/c.py", "a/**", True),
        ("a/b/c.py", "**/*.py", True),
        ("a/.hidden.py", "**/*.py", True),
        (".hidden", "*", True),
        ("a", "a/", True),
        ("a/x.py", "./a/*.py", True),
        ("a/b", "a//b", True),
        (".", "*", False),
        ("dir/.hidden", "**/*.py", False),
        ("src/foo.py", "src/*.py", True),
        ("src/a/foo.py", "src/*.py", False),
    )
    for path, pattern, expected in cases:
        assert PurePosixPath(path).full_match(pattern) is expected
        assert matches(path, (pattern,)) is expected
    globs = tuple(f"large{i}/**/*.py" for i in range(600))
    paths = tuple(f"other/{i}/file.txt" for i in range(200))
    translated = count_translations(monkeypatch)
    started = time.perf_counter()
    assert not any(matches(path, globs) for path in paths)
    assert time.perf_counter() - started < 3.0
    assert translated == list(globs)


def test_git_failure_raises(tmp_path: Path) -> None:
    with pytest.raises(subprocess.CalledProcessError):
        tracked_files(tmp_path, make_cfg())


def test_test_lines_count_toward_tests_module() -> None:
    cfg = make_cfg(modules=(module("tests", "tests/**"), module("a", "a/**")))
    result = module_lines(cfg, {"a/x.py": 3}, {"tests/t.py": 5})
    assert result == {"tests": 5, "a": 3, "unassigned": 0}


def test_test_file_under_src_counts_only_toward_tests_module() -> None:
    cfg = make_cfg(modules=(module("src", "src/**"), module("tests", "tests/**")))
    result = module_lines(cfg, {"src/a.py": 2}, {"src/test_x.py": 5})
    assert result == {"src": 2, "tests": 5, "unassigned": 0}


def test_unmatched_test_file_never_counts_as_unassigned() -> None:
    cfg = make_cfg(modules=(module("a", "a/**"),))
    result = module_lines(cfg, {"a/x.py": 3}, {"tests/t.py": 5})
    assert result == {"a": 3, "unassigned": 0}


def test_no_test_counts_leaves_module_lines_unchanged() -> None:
    cfg = make_cfg(modules=(module("a", "a/**"),))
    assert module_lines(cfg, {"a/x.py": 3, "o.py": 1}) == {"a": 3, "unassigned": 1}


def test_test_file_under_a_source_module_is_not_counted_without_tests_module() -> None:
    cfg = make_cfg(modules=(module("src", "src/**"),))
    result = module_lines(cfg, {"src/a.py": 2}, {"src/test_x.py": 5})
    assert result == {"src": 2, "unassigned": 0}


def test_test_file_matching_a_module_counts_toward_it_not_tests() -> None:
    cfg = make_cfg(
        modules=(
            module("tests", "tests/**"),
            module("a", "a/**", tests=("tests/test_a*.py",)),
        )
    )
    result = module_lines(cfg, {"a/x.py": 3}, {"tests/test_a.py": 5})
    assert result == {"tests": 0, "a": 8, "unassigned": 0}


def test_unmatched_test_file_still_counts_toward_tests_module() -> None:
    cfg = make_cfg(
        modules=(
            module("tests", "tests/**"),
            module("a", "a/**", tests=("tests/test_a*.py",)),
        )
    )
    result = module_lines(cfg, {}, {"tests/test_a.py": 5, "tests/test_b.py": 7})
    assert result == {"tests": 7, "a": 5, "unassigned": 0}


def test_unmatched_test_file_counts_nowhere_without_tests_module() -> None:
    cfg = make_cfg(modules=(module("a", "a/**", tests=("tests/test_a*.py",)),))
    result = module_lines(cfg, {"a/x.py": 3}, {"tests/test_b.py": 7})
    assert result == {"a": 3, "unassigned": 0}
    assert module_of_test(cfg, "tests/test_b.py") is None


def test_test_file_counts_toward_only_the_first_matching_module() -> None:
    cfg = make_cfg(
        modules=(
            module("a.sub", "a/sub/**", tests=("tests/sub/**",)),
            module("a", "a/**", tests=("tests/**",)),
            module("tests", "tests/**"),
        )
    )
    result = module_lines(cfg, {}, {"tests/sub/test_x.py": 4, "tests/test_y.py": 2})
    assert result == {"a.sub": 4, "a": 2, "tests": 0, "unassigned": 0}
    assert sum(result.values()) == 6
