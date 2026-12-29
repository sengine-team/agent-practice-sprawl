"""Tests for finding portfolio repos and storing snapshots."""

from __future__ import annotations

import os
import subprocess
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.portfolio.snapshot import load_snapshots, write_snapshot
from agent_practice_sprawl.portfolio.tools.repo_config import (
    PortfolioConfig,
    PortfolioConfigError,
    load_portfolio_config,
)
from agent_practice_sprawl.portfolio.tools.repos import (
    discover,
    find_repos,
    origin_name,
)

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 11, 23, tzinfo=UTC)


def git(repo: Path, *args: str, when: datetime | None = None) -> str:
    stamp = (when or NOW - timedelta(days=1)).isoformat()
    env = {
        **os.environ,
        "GIT_AUTHOR_DATE": stamp,
        "GIT_COMMITTER_DATE": stamp,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    done = subprocess.run(
        ["git", "-c", "maintenance.auto=false", *args],
        cwd=repo,
        env=env,
        text=True,
        check=True,
        capture_output=True,
    )
    return done.stdout.strip()


def make_repo(
    path: Path, files: dict[str, str] | None = None, when: datetime | None = None
) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    for name, text in (files or {"a.py": "x = 1\n"}).items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text, encoding="utf-8")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "first", when=when)
    return path


def cfg(root: Path, *exclude: str) -> PortfolioConfig:
    return PortfolioConfig(roots=(root,), exclude=frozenset(exclude))


def test_inactive_repo_skipped(tmp_path: Path) -> None:
    make_repo(tmp_path / "live")
    make_repo(tmp_path / "old", when=NOW - timedelta(days=61))
    names = [r.path.name for r in find_repos(cfg(tmp_path), NOW)]
    assert names == ["live"]


def test_worktrees_and_clones_count_once(tmp_path: Path) -> None:
    main = make_repo(tmp_path / "main")
    git(main, "worktree", "add", "-q", str(tmp_path / "wt"), "-b", "side")
    (tmp_path / "wt" / "b.py").write_text("y = 2\n", encoding="utf-8")
    git(tmp_path / "wt", "add", "-A")
    git(tmp_path / "wt", "commit", "-q", "-m", "newer", when=NOW)
    git(tmp_path, "clone", "-q", str(main), str(tmp_path / "clone"))
    repos = find_repos(cfg(tmp_path), NOW)
    assert [r.path.name for r in repos] == ["wt"]
    assert repos[0].root_commit == git(main, "rev-list", "--max-parents=0", "HEAD")


def test_excluded_names_skipped(tmp_path: Path) -> None:
    make_repo(tmp_path / "keep")
    make_repo(tmp_path / "skip", {"z.py": "z = 1\n"})
    names = [r.path.name for r in find_repos(cfg(tmp_path, "skip"), NOW)]
    assert names == ["keep"]


def test_repo_mid_rebase_read_from_head(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "busy")
    git(repo, "checkout", "-q", "-b", "other")
    (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
    git(repo, "commit", "-qam", "other")
    git(repo, "checkout", "-q", "main")
    (repo / "a.py").write_text("x = 3\n", encoding="utf-8")
    git(repo, "commit", "-qam", "main")
    clean = find_repos(cfg(tmp_path), NOW)[0]
    assert not clean.mid_rebase
    with pytest.raises(subprocess.CalledProcessError):
        git(repo, "rebase", "other")
    stuck = find_repos(cfg(tmp_path), NOW)[0]
    assert stuck.mid_rebase
    assert stuck.head == git(repo, "rev-parse", "HEAD")
    assert stuck.languages == frozenset({"python"})


def test_toolchains_detected(tmp_path: Path) -> None:
    make_repo(
        tmp_path / "multi",
        {
            "uv.lock": "",
            "Cargo.toml": "",
            "package.json": "{}",
            "CMakeLists.txt": "",
            "Makefile": "",
            "src/main.rs": "",
            "web/app.ts": "",
            "sub/package.json": "{}",
        },
    )
    make_repo(tmp_path / "plain", {"sub/Makefile": ""})
    repos = {r.path.name: r for r in find_repos(cfg(tmp_path), NOW)}
    assert repos["multi"].toolchains == {"uv", "cargo", "npm", "cmake", "make"}
    assert repos["multi"].languages == {"rust", "typescript"}
    assert repos["plain"].toolchains == frozenset()


def test_load_portfolio_config(tmp_path: Path) -> None:
    path = tmp_path / "portfolio.toml"
    path.write_text('roots = ["/a", "/b"]\nexclude = ["x"]\n', encoding="utf-8")
    loaded = load_portfolio_config(path)
    assert [r.as_posix() for r in loaded.roots] == ["/a", "/b"]
    assert loaded.exclude == {"x"}
    path.write_text("roots = []\n", encoding="utf-8")
    with pytest.raises(PortfolioConfigError):
        load_portfolio_config(path)
    with pytest.raises(PortfolioConfigError):
        load_portfolio_config(tmp_path / "missing.toml")


def test_vulnerability_lookup_must_be_a_boolean(tmp_path: Path) -> None:
    path = tmp_path / "portfolio.toml"
    path.write_text('roots = ["/a"]\n', encoding="utf-8")
    assert load_portfolio_config(path).vulnerability_lookup is True
    path.write_text('roots = ["/a"]\nvulnerability_lookup = "no"\n', encoding="utf-8")
    with pytest.raises(PortfolioConfigError, match="must be true or false"):
        load_portfolio_config(path)


def test_snapshots_newest_first(tmp_path: Path) -> None:
    state = tmp_path / "state"
    for day in ("2026-11-02", "2026-11-16", "2026-11-09"):
        write_snapshot(state, day, {"day": day})
    (state / "2026-10-26.json").write_text("not json", encoding="utf-8")
    got = load_snapshots(state, 3)
    assert [s["day"] for s in got] == ["2026-11-16", "2026-11-09", "2026-11-02"]
    assert (
        state / "latest.json"
    ).resolve().name == "2026-11-09.json"  # last one written
    assert load_snapshots(tmp_path / "none", 4) == []
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        write_snapshot(state, "../x", {})


@pytest.mark.skipif(
    os.name != "posix",
    reason="chmod 0 does not hide a directory on Windows",
)
def test_unreadable_and_file_roots_skipped(tmp_path: Path) -> None:
    good = tmp_path / "good"
    make_repo(good / "r")
    locked = tmp_path / "locked"
    locked.mkdir()
    afile = tmp_path / "afile"
    afile.write_text("x", encoding="utf-8")
    config = PortfolioConfig(
        roots=(locked, afile, tmp_path / "missing", good), exclude=frozenset()
    )
    locked.chmod(0)
    try:
        names = [r.path.name for r in find_repos(config, NOW)]
    finally:
        locked.chmod(0o700)
    assert names == ["r"]


def test_non_ascii_file_name_keeps_suffix(tmp_path: Path) -> None:
    make_repo(tmp_path / "r", {"café.py": "x = 1\n"})
    assert find_repos(cfg(tmp_path), NOW)[0].languages == {"python"}


def test_last_commit_is_utc_and_now_must_be_aware(tmp_path: Path) -> None:
    make_repo(tmp_path / "r", when=NOW - timedelta(days=1))
    assert find_repos(cfg(tmp_path), NOW)[0].last_commit == "2026-11-22T00:00:00+00:00"
    with pytest.raises(ValueError, match="timezone-aware"):
        find_repos(cfg(tmp_path), NOW.replace(tzinfo=None))


def test_linked_worktree_mid_merge_marked(tmp_path: Path) -> None:
    main = make_repo(tmp_path / "main")
    wt = tmp_path / "wt"
    git(main, "worktree", "add", "-q", str(wt), "-b", "side")
    (wt / "a.py").write_text("x = 2\n", encoding="utf-8")
    git(wt, "commit", "-qam", "side", when=NOW)
    (main / "a.py").write_text("x = 3\n", encoding="utf-8")
    git(main, "commit", "-qam", "main")
    with pytest.raises(subprocess.CalledProcessError):
        git(wt, "merge", "main")
    found = {r.path.name: r for r in find_repos(cfg(tmp_path), NOW)}
    assert list(found) == ["wt"]
    stuck = found["wt"]
    assert stuck.mid_rebase
    assert stuck.head == git(wt, "rev-parse", "HEAD")


def test_unusable_folders_skipped(tmp_path: Path) -> None:
    (tmp_path / "plain").mkdir()
    (tmp_path / "empty").mkdir()
    git(tmp_path / "empty", "init", "-q")
    bare = tmp_path / "bare"
    bare.mkdir()
    git(bare, "init", "-q", "--bare")
    make_repo(tmp_path / "ok")
    assert [r.path.name for r in find_repos(cfg(tmp_path), NOW)] == ["ok"]


def test_config_not_utf8(tmp_path: Path) -> None:
    path = tmp_path / "portfolio.toml"
    path.write_bytes(b"roots = ['\xff']\n")
    with pytest.raises(PortfolioConfigError):
        load_portfolio_config(path)


def clone(source: Path, dest: Path) -> Path:
    git(source.parent, "clone", "-q", str(source), str(dest))
    git(dest, "remote", "remove", "origin")
    return dest


def commit_in(repo: Path, name: str, when: datetime) -> None:
    (repo / name).write_text(f"{name} = 1\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", name, when=when)


def test_stable_name_survives_a_newer_clone(tmp_path: Path) -> None:
    first = make_repo(tmp_path / "story-tool", when=NOW - timedelta(days=5))
    draft = clone(first, tmp_path / "story-tool-draft")
    audit = clone(first, tmp_path / "story-tool-audit")
    commit_in(draft, "draft.py", NOW - timedelta(days=2))
    (before,) = find_repos(cfg(tmp_path), NOW)
    commit_in(audit, "audit.py", NOW - timedelta(days=1))
    (after,) = find_repos(cfg(tmp_path), NOW)
    assert (before.name, before.path.name) == ("story-tool", "story-tool-draft")
    assert (after.name, after.path.name) == ("story-tool", "story-tool-audit")
    assert before.root_commit == after.root_commit
    assert before.clones == after.clones == 3


def test_origin_url_names_the_repo(tmp_path: Path) -> None:
    work = make_repo(tmp_path / "tool-work")
    git(work, "remote", "add", "origin", "git@example.invalid:me/tool.git")
    (repo,) = find_repos(cfg(tmp_path), NOW)
    assert repo.name == "tool"


@pytest.mark.parametrize(
    ("url", "name"),
    [
        ("https://example.invalid/me/tool.git", "tool"),
        ("https://example.invalid/me/tool/", "tool"),
        ("git@example.invalid:tool.git", "tool"),
        ("/srv/git/tool/.git", "tool"),
        ("../tool", "tool"),
        ("https://example.invalid/", "example.invalid"),
        ("/", None),
        ("..", None),
        ("", None),
    ],
)
def test_origin_name(url: str, name: str | None) -> None:
    assert origin_name(url) == name


def test_same_name_for_two_histories_is_suffixed(tmp_path: Path) -> None:
    one = make_repo(tmp_path / "a" / "tools", {"one.py": "x = 1\n"})
    two = make_repo(tmp_path / "b" / "tools", {"two.py": "x = 2\n"})
    config = PortfolioConfig(
        roots=(tmp_path / "a", tmp_path / "b"), exclude=frozenset()
    )
    names = {r.path: r.name for r in find_repos(config, NOW)}
    first = git(one, "rev-list", "--max-parents=0", "HEAD")
    second = git(two, "rev-list", "--max-parents=0", "HEAD")
    keeper, other = (one, two) if first < second else (two, one)
    assert names == {keeper: "tools", other: f"tools-{max(first, second)[:8]}"}


def test_owners_cover_excluded_and_inactive_folders(tmp_path: Path) -> None:
    live = make_repo(tmp_path / "live", when=NOW - timedelta(days=90))
    clone(live, tmp_path / "live-old")
    commit_in(live, "new.py", NOW - timedelta(days=1))
    make_repo(tmp_path / "skip", {"z.py": "z = 1\n"})
    make_repo(tmp_path / "old", {"o.py": "o = 1\n"}, when=NOW - timedelta(days=90))
    (tmp_path / "plain").mkdir()
    found = discover(cfg(tmp_path, "skip"), NOW)
    assert [r.name for r in found.repos] == ["live"]
    assert found.owners == {
        tmp_path / "live": "live",
        tmp_path / "live-old": "live",
        tmp_path / "skip": "skip",
        tmp_path / "old": "old",
    }


def test_exclude_matches_folder_names_only(tmp_path: Path) -> None:
    first = make_repo(tmp_path / "tools")
    clone(first, tmp_path / "renamed-tools")
    found = discover(cfg(tmp_path, "tools"), NOW)
    (repo,) = found.repos
    assert repo.path.name == "renamed-tools"
    assert repo.name == "tools"
    assert found.owners[tmp_path / "tools"] == "tools"


def shallow_clone(source: Path, dest: Path) -> Path:
    git(source.parent, "clone", "-q", "--depth", "1", f"file://{source}", str(dest))
    return dest


def test_shallow_clone_does_not_rename_the_full_repo(tmp_path: Path) -> None:
    full = make_repo(tmp_path / "work" / "app")
    commit_in(full, "b.py", NOW - timedelta(days=1))
    git(full, "remote", "add", "origin", "https://example.invalid/me/app.git")
    (before,) = find_repos(cfg(tmp_path / "work"), NOW)
    shallow = shallow_clone(full, tmp_path / "work" / "app-shallow")
    assert git(shallow, "rev-parse", "--is-shallow-repository") == "true"
    git(shallow, "remote", "set-url", "origin", "https://example.invalid/me/app.git")
    found = discover(cfg(tmp_path / "work"), NOW)
    names = {r.path.name: r.name for r in found.repos}
    assert names["app"] == before.name == "app"
    assert found.owners[full] == "app"
    suffixed = found.owners[shallow]
    assert suffixed.startswith("app-")
    assert suffixed != "app"


def test_unrelated_repo_with_same_origin_basename_gets_the_suffix(
    tmp_path: Path,
) -> None:
    first = make_repo(tmp_path / "app")
    clone(first, tmp_path / "app-copy")
    other = make_repo(tmp_path / "other", {"o.py": "o = 1\n"})
    git(other, "remote", "add", "origin", "https://example.invalid/me/app.git")
    owners = discover(cfg(tmp_path), NOW).owners
    assert owners[first] == owners[tmp_path / "app-copy"] == "app"
    assert owners[other].startswith("app-")


def test_clash_prefers_older_root_then_smaller_sha(tmp_path: Path) -> None:
    older = make_repo(
        tmp_path / "a" / "tools", {"one.py": "x = 1\n"}, when=NOW - timedelta(days=9)
    )
    newer = make_repo(tmp_path / "b" / "tools", {"two.py": "x = 2\n"})
    config = PortfolioConfig(
        roots=(tmp_path / "b", tmp_path / "a"), exclude=frozenset()
    )
    owners = discover(config, NOW).owners
    assert owners[older] == "tools"
    assert owners[newer].startswith("tools-")
