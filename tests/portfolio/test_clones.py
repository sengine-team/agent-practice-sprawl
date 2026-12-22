"""Tests for copied code across repos, drift and stale copies."""

from __future__ import annotations

import errno
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.portfolio.clones import (
    CloneGroup,
    cross_repo_groups,
    drift,
    git_last_change,
    groups_from_pairs,
    stale,
)
from agent_practice_sprawl.portfolio.farm import build_farm
from agent_practice_sprawl.portfolio.repos import find_repos, repo_names
from agent_practice_sprawl.tools import ToolResult
from test_repos import NOW, cfg, git, make_repo

if TYPE_CHECKING:
    from collections.abc import Callable

    from agent_practice_sprawl.portfolio.repos import Repo

BLOCK = "".join(
    f"def step_{n}(value: int) -> int:\n    return value * {n} + {n + 1}\n"
    for n in range(10)
)
"""Twenty lines of code that three repos share."""

OTHER_BLOCK = "".join(
    f"def other_{n}(text: str) -> str:\n    return text + '{n}' * {n + 2}\n"
    for n in range(10)
)


def three_repos(tmp_path: Path, **extra: dict[str, str]) -> list[Repo]:
    root = tmp_path / "src"
    for name in ("alpha", "beta", "gamma"):
        # A distinct file gives each repo its own root commit; equal ones count once.
        files = {"lib/shared.py": BLOCK, f"{name}.py": f"n = '{name}'\n"}
        files |= extra.get(name, {})
        make_repo(root / name, files)
    return find_repos(cfg(root), NOW)


def clock(ages: dict[str, int]) -> Callable[[str, str], datetime]:
    return lambda repo, _path: NOW - timedelta(days=ages[repo])


def group_of(repos: list[Repo], tmp_path: Path) -> list[CloneGroup]:
    farm = tmp_path / "farm"
    index = build_farm(repos, farm).index
    found = cross_repo_groups(farm, index)
    assert not isinstance(found, ToolResult), found.error
    return found


@pytest.mark.slow
def test_group_across_three_repos(tmp_path: Path) -> None:
    groups = group_of(three_repos(tmp_path), tmp_path)
    assert len(groups) == 1
    assert {member[0] for member in groups[0].members} == {"alpha", "beta", "gamma"}
    assert groups[0].lines >= 15


@pytest.mark.slow
def test_same_repo_clone_ignored(tmp_path: Path) -> None:
    root = tmp_path / "src"
    make_repo(root / "solo", {"a/one.py": BLOCK, "b/two.py": BLOCK})
    make_repo(root / "other", {"x.py": "y = 2\n"})
    assert group_of(find_repos(cfg(root), NOW), tmp_path) == []


def test_pairs_inside_one_repo_dropped() -> None:
    index = {
        "/f/a/x.py": ("a", "x.py"),
        "/f/a/y.py": ("a", "y.py"),
        "/f/b/x.py": ("b", "x.py"),
    }
    inside = (("/f/a/x.py", 1, 20), ("/f/a/y.py", 1, 20))
    across = (("/f/a/x.py", 1, 20), ("/f/b/x.py", 3, 22))
    assert groups_from_pairs([inside], index) == []
    (group,) = groups_from_pairs([inside, across], index)
    assert group.members == (("a", "x.py", 1, 20), ("b", "x.py", 3, 22))


def test_drift_when_one_copy_edited(tmp_path: Path) -> None:
    group = CloneGroup("g", (("a", "p", 1, 20), ("b", "p", 1, 20)), 20)
    assert drift(group, clock({"a": 3, "b": 200}), NOW)
    assert not drift(group, clock({"a": 3, "b": 4}), NOW)
    assert not drift(group, clock({"a": 100, "b": 200}), NOW)


def test_drift_reads_git_history(tmp_path: Path) -> None:
    repos = three_repos(tmp_path)
    reader = git_last_change(repo_names(repos))
    assert reader("alpha", "lib/shared.py") == NOW - timedelta(days=1)
    assert reader("alpha", "missing.py") == datetime.fromtimestamp(0, UTC)
    with pytest.raises(ValueError, match="timezone"):
        stale(CloneGroup("g", (("a", "p", 1, 2),), 600), reader, datetime(2026, 1, 1))


def test_stale_copy_detected() -> None:
    members = (("a", "p", 1, 600), ("b", "p", 1, 600))
    big = CloneGroup("g", members, 600)
    assert stale(big, clock({"a": 1, "b": 120}), NOW)
    assert not stale(big, clock({"a": 1, "b": 60}), NOW)
    assert not stale(CloneGroup("g", members, 499), clock({"a": 1, "b": 120}), NOW)


def test_farm_has_no_directory_links(tmp_path: Path) -> None:
    repos = three_repos(tmp_path)
    repo = repos[0]
    (repo.path / "lib" / "shared.py").write_text("dirty = 1\n", encoding="utf-8")
    (repo.path / "untracked.py").write_text("x = 1\n", encoding="utf-8")
    farm = tmp_path / "farm"
    built = build_farm(repos, farm)
    index = built.index
    assert index
    assert not built.skipped
    for path in farm.rglob("*"):
        assert not path.is_symlink(), path
    farmed = farm / "alpha" / "lib" / "shared.py"
    assert farmed.read_text(encoding="utf-8") == BLOCK
    assert not (farm / "alpha" / "untracked.py").exists()
    assert str(farmed.resolve()) in index
    assert git(repo.path, "status", "--porcelain").count("\n") <= 1


def test_clones_failure_is_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repos = three_repos(tmp_path)
    farm = tmp_path / "farm"
    index = build_farm(repos, farm).index
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", str(tmp_path / "no-such-jscpd"))
    assert isinstance(cross_repo_groups(farm, index), ToolResult)


@pytest.mark.slow
def test_two_blocks_in_same_files_make_one_group(tmp_path: Path) -> None:
    def both(name: str) -> dict[str, str]:
        gap = f"\nmarker = '{name}'\nother_marker = {len(name)} * 7\n\n"
        return {"lib/shared.py": BLOCK + gap + OTHER_BLOCK}

    repos = three_repos(
        tmp_path, alpha=both("alpha"), beta=both("beta"), gamma=both("gamma")
    )
    (group,) = group_of(repos, tmp_path)
    assert group.fragments == 2
    assert group.lines >= 38
    assert len(group.members) == 3


def test_repo_over_byte_cap_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("agent_practice_sprawl.portfolio.farm.MAX_REPO_BYTES", 10)
    built = build_farm(three_repos(tmp_path), tmp_path / "farm")
    assert built.index == {}
    assert [item.repo for item in built.skipped] == ["alpha", "beta", "gamma"]
    assert "MB" in built.skipped[0].reason or "over" in built.skipped[0].reason


def test_non_source_and_oversize_files_stay_out(tmp_path: Path) -> None:
    extra = {"alpha": {"notes.txt": "hi\n", "big.py": "x = 1\n" * 300_000}}
    built = build_farm(three_repos(tmp_path, **extra), tmp_path / "farm")
    names = {path for _, path in built.index.values()}
    assert "notes.txt" not in names
    assert "big.py" not in names
    assert "lib/shared.py" in names


def test_clones_timeout_is_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repos = three_repos(tmp_path)
    farm = tmp_path / "farm"
    index = build_farm(repos, farm).index
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_JSCPD",
        f"{sys.executable} -c 'import time; time.sleep(5)'",
    )
    result = cross_repo_groups(farm, index, timeout=0.3)
    assert isinstance(result, ToolResult)
    assert "timeout" in result.error


@pytest.mark.slow
def test_dash_and_glob_repo_names_are_safe(tmp_path: Path) -> None:
    root = tmp_path / "src"
    for name in ("-dash", "g[1]"):
        make_repo(root / name, {"lib/shared.py": BLOCK, "id.py": f"n = '{name}'\n"})
    (group,) = group_of(find_repos(cfg(root), NOW), tmp_path)
    assert {member[0] for member in group.members} == {"-dash", "g[1]"}


def add_long_name(repo: Path) -> str:
    """Commit a file whose name is too long for any Linux file system."""
    name = "x" * 300 + ".py"
    sha = git(repo, "hash-object", "-w", "alpha.py")
    git(repo, "update-index", "--add", "--cacheinfo", f"100644,{sha},deep/{name}")
    git(repo, "commit", "-q", "-m", "long name")
    return f"deep/{name}"


def test_file_name_too_long_skips_only_that_file(tmp_path: Path) -> None:
    repos = three_repos(tmp_path)
    long_name = add_long_name(repos[0].path)
    repos = find_repos(cfg(tmp_path / "src"), NOW)
    built = build_farm(repos, tmp_path / "farm")
    assert [(s.repo, s.transient) for s in built.skipped] == [("alpha", False)], (
        built.skipped
    )
    assert long_name in built.skipped[0].reason
    assert "too long" in built.skipped[0].reason
    assert ("alpha", "lib/shared.py") in built.index.values()
    assert ("alpha", long_name) not in built.index.values()


def test_write_failure_skips_the_repo_and_clears_its_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repos = three_repos(tmp_path)

    def refuse(_self: Path, _data: bytes) -> int:
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(Path, "write_bytes", refuse)
    built = build_farm(repos, tmp_path / "farm")
    assert [(s.repo, s.transient) for s in built.skipped] == [
        ("alpha", True),
        ("beta", True),
        ("gamma", True),
    ]
    assert "Permission denied" in built.skipped[0].reason
    assert built.index == {}
    assert list((tmp_path / "farm").iterdir()) == []


def test_size_cap_skip_is_not_transient(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("agent_practice_sprawl.portfolio.farm.MAX_REPO_BYTES", 10)
    built = build_farm(three_repos(tmp_path), tmp_path / "farm")
    assert {s.transient for s in built.skipped} == {False}


def test_cleanup_failure_after_a_stream_failure_is_skipped_not_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse_write(_self: Path, _data: bytes) -> int:
        raise PermissionError(errno.EACCES, "Permission denied")

    def refuse_remove(_path: object) -> None:
        raise OSError(errno.EBUSY, "Device or resource busy")

    monkeypatch.setattr(Path, "write_bytes", refuse_write)
    monkeypatch.setattr(
        "agent_practice_sprawl.portfolio.farm.shutil.rmtree", refuse_remove
    )
    built = build_farm(three_repos(tmp_path), tmp_path / "farm")
    assert [s.repo for s in built.skipped] == ["alpha", "beta", "gamma"]
    assert "Permission denied" in built.skipped[0].reason
    assert "Device or resource busy" in built.skipped[0].reason
    assert built.index == {}


def test_groups_from_pairs_strips_windows_extended_prefix() -> None:
    index = {"/f/a/x.py": ("a", "x.py"), "/f/b/x.py": ("b", "x.py")}
    pair = (("//?//f/a/x.py", 1, 20), ("//?//f/b/x.py", 3, 22))
    (group,) = groups_from_pairs([pair], index)
    assert group.members == (("a", "x.py", 1, 20), ("b", "x.py", 3, 22))


def test_name_too_long_recognizes_windows_errors() -> None:
    from agent_practice_sprawl.portfolio.blobstream import _name_too_long

    class _WinOSError(OSError):
        def __init__(self, code: int, err: int | None = None) -> None:
            super().__init__(err, f"winerror {code}")
            self._code = code

        @property
        def winerror(self) -> int:
            return self._code

    long_path = Path("deep") / ("x" * 300 + ".py")
    assert _name_too_long(Path("a.py"), _WinOSError(206))
    assert _name_too_long(long_path, _WinOSError(3))
    assert not _name_too_long(Path("short.py"), _WinOSError(3))
    assert not _name_too_long(
        long_path, _WinOSError(15, errno.ENOENT), platform="win32"
    )
    assert not _name_too_long(
        long_path, _WinOSError(53, errno.EINVAL), platform="win32"
    )
    crt_enoent = FileNotFoundError(errno.ENOENT, "No such file or directory")
    crt_einval = OSError(errno.EINVAL, "Invalid argument")
    crt_eacces = PermissionError(errno.EACCES, "Permission denied")
    assert _name_too_long(long_path, crt_enoent, platform="win32")
    assert _name_too_long(long_path, crt_einval, platform="win32")
    assert not _name_too_long(long_path, crt_eacces, platform="win32")
    assert not _name_too_long(Path("short.py"), crt_enoent, platform="win32")
    assert not _name_too_long(long_path, crt_enoent, platform="linux")
    assert not _name_too_long(long_path, crt_einval, platform="linux")
