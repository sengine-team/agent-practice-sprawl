"""The scan never makes git fetch objects into a scanned partial clone."""

from __future__ import annotations

import os
import shlex
import shutil
import stat
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.portfolio.code_steps import commit_history
from agent_practice_sprawl.portfolio.reuse.symlinks import committed_symlinks
from agent_practice_sprawl.portfolio.tools.farm import build_farm
from agent_practice_sprawl.portfolio.tools.repo_git import GIT_ENV, lazy_fetch_off
from agent_practice_sprawl.portfolio.tools.repos import find_repos, repo_names
from agent_practice_sprawl.portfolio.tools.sizer import GIT_SIZER_ENV, history_size
from agent_practice_sprawl.readers import history
from agent_practice_sprawl.readers.tool_result import ToolResult
from test_repos import NOW, cfg, git, make_repo

if TYPE_CHECKING:
    from pathlib import Path

ABSENT = "object not present locally (partial clone)"


def objects_of(clone: Path) -> list[str]:
    """Every file under the clone's object store, sorted (excluding temporary *.lock)."""
    base = clone / ".git" / "objects"
    return sorted(
        str(p.relative_to(base))
        for p in base.rglob("*")
        if p.is_file() and not p.name.endswith(".lock")
    )


def partial_clone(tmp_path: Path, files: dict[str, str]) -> Path:
    """A blobless ``--no-checkout`` clone of a repo holding ``files`` and a symlink."""
    origin = make_repo(tmp_path / "origin", files)
    (origin / "link").symlink_to("a.py")
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "link")
    remote = tmp_path / "remote.git"
    git(tmp_path, "clone", "-q", "--bare", str(origin), str(remote))
    git(remote, "config", "uploadpack.allowFilter", "true")
    git(remote, "config", "uploadpack.allowAnySHA1InWant", "true")
    root = tmp_path / "work"
    root.mkdir()
    git(
        root,
        "clone",
        "-q",
        "--filter=blob:none",
        "--no-checkout",
        f"file://{remote}",
        str(root / "clone"),
    )
    return root / "clone"


def test_farm_of_partial_clone_fetches_nothing_and_skips_blobs(tmp_path: Path) -> None:
    clone = partial_clone(tmp_path, {"a.py": "x = 1\n", "b.py": "y = 2\n"})
    before = objects_of(clone)
    repos = find_repos(cfg(clone.parent), NOW)
    farm = build_farm(repos, tmp_path / "farm")
    assert objects_of(clone) == before
    assert farm.index == {}
    assert sorted(s.reason for s in farm.skipped) == [
        f"{ABSENT}: a.py",
        f"{ABSENT}: b.py",
    ]
    assert {s.repo for s in farm.skipped} == set(repo_names(repos))
    assert not any(s.transient for s in farm.skipped)


def test_farm_keeps_the_blobs_a_partial_clone_has(tmp_path: Path) -> None:
    clone = partial_clone(tmp_path, {"a.py": "x = 1\n", "b.py": "y = 2\n"})
    git(clone, "cat-file", "blob", git(clone, "rev-parse", "HEAD:b.py"))
    # The blob is fetched now, by the test, as setup. Count objects after.
    before = objects_of(clone)
    farm = build_farm(find_repos(cfg(clone.parent), NOW), tmp_path / "farm")
    assert objects_of(clone) == before
    assert [s.reason for s in farm.skipped] == [f"{ABSENT}: a.py"]
    assert [path for _, path in farm.index.values()] == ["b.py"]


def test_symlinks_of_partial_clone_fetch_nothing(tmp_path: Path) -> None:
    clone = partial_clone(tmp_path, {"a.py": "x = 1\n"})
    before = objects_of(clone)
    assert committed_symlinks(clone) == [("link", None)]
    assert objects_of(clone) == before


def test_sizer_failure_on_partial_clone_is_unavailable_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clone = partial_clone(tmp_path, {"a.py": "x = 1\n"})
    before = objects_of(clone)
    monkeypatch.setenv(GIT_SIZER_ENV, "false")
    repo = find_repos(cfg(clone.parent), NOW)[0]
    assert isinstance(history_size(repo), ToolResult)
    assert objects_of(clone) == before


def stub_printing_env(tmp_path: Path, name: str) -> tuple[Path, Path]:
    """An executable that writes ``GIT_NO_LAZY_FETCH`` to a file, and that file."""
    seen = tmp_path / f"{name}.seen"
    stub = tmp_path / name
    stub.write_text(
        f'#!/bin/sh\necho "${{GIT_NO_LAZY_FETCH-unset}}" > {shlex.quote(seen.as_posix())}\nexit 1\n',
        encoding="utf-8",
        newline="\n",
    )
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    return stub, seen


def test_git_helper_runs_with_lazy_fetch_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub, seen = stub_printing_env(tmp_path, "fakegit")
    monkeypatch.setenv(GIT_ENV, str(stub))
    monkeypatch.delenv("GIT_NO_LAZY_FETCH", raising=False)
    committed_symlinks(tmp_path)
    assert seen.read_text(encoding="utf-8").strip() == "1"


def test_sizer_runs_with_lazy_fetch_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub, seen = stub_printing_env(tmp_path, "fakesizer")
    monkeypatch.setenv(GIT_SIZER_ENV, str(stub))
    monkeypatch.delenv("GIT_NO_LAZY_FETCH", raising=False)
    repo = find_repos(cfg(make_repo(tmp_path / "w" / "r").parent), NOW)[0]
    history_size(repo)
    assert seen.read_text(encoding="utf-8").strip() == "1"


@pytest.mark.skipif(
    os.name != "posix", reason="the git stand-in is an extensionless shell script"
)
def test_every_git_process_gets_the_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Direct ``subprocess`` starts (cat-file, core history) pass it too."""
    real = shutil.which("git")
    assert real is not None
    shim = tmp_path / "shim"
    shim.mkdir()
    log = tmp_path / "git.log"
    wrapper = shim / "git"
    wrapper.write_text(
        f'#!/bin/sh\necho "$1 ${{GIT_NO_LAZY_FETCH-unset}}" >> {log}\nexec {real} "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
    repo = make_repo(tmp_path / "w" / "r", {"a.py": "x = 1\n"})
    (repo / "l").symlink_to("a.py")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "l")
    monkeypatch.setenv("PATH", f"{shim}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("GIT_NO_LAZY_FETCH", raising=False)
    committed_symlinks(repo)
    build_farm(find_repos(cfg(repo.parent), NOW), tmp_path / "farm")
    commit_history(repo)
    with lazy_fetch_off():
        history.commit_file_sets(repo)
    lines = log.read_text(encoding="utf-8").splitlines()
    assert {line.split()[0] for line in lines} >= {"ls-tree", "cat-file", "log"}
    assert {line.split()[-1] for line in lines} == {"1"}
    assert "GIT_NO_LAZY_FETCH" not in os.environ


def test_lazy_fetch_off_puts_the_old_value_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GIT_NO_LAZY_FETCH", "0")
    with lazy_fetch_off():
        assert os.environ["GIT_NO_LAZY_FETCH"] == "1"
    assert os.environ["GIT_NO_LAZY_FETCH"] == "0"
    monkeypatch.delenv("GIT_NO_LAZY_FETCH")
    with lazy_fetch_off(), pytest.raises(RuntimeError):
        raise RuntimeError
    assert "GIT_NO_LAZY_FETCH" not in os.environ
