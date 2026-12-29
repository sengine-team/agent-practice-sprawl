from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.readers.gitcalls import merge_base
from test_diffsize import add_lines, cfg, check_diff, diff_size, git, make_repo

if TYPE_CHECKING:
    from pathlib import Path


def test_no_merge_base_skips(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "orphan")
    (root / "a.txt").write_text("a\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "one")
    assert merge_base(root, cfg()) is None
    assert diff_size(root, cfg()) is None
    findings, note = check_diff(root, cfg())
    assert findings == []
    assert note is not None
    assert "skipped" in note


def test_base_override_picks_branch(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    add_lines(root, "a.txt", 3)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "three")
    git(root, "switch", "-q", "-c", "topic")
    add_lines(root, "b.txt", 7)
    assert diff_size(root, cfg()) == (10, 2)
    config = parse_config('[growth]\nbase = "feature"\n')
    assert merge_base(root, config) is not None
    assert diff_size(root, config) == (7, 1)


def test_default_bases_prefer_master_over_main(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    git(root, "branch", "master")
    add_lines(root, "m.txt", 2)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "on master")
    git(root, "branch", "-f", "master")
    git(root, "switch", "-q", "-c", "topic")
    add_lines(root, "t.txt", 4)
    found = merge_base(root, cfg())
    assert found is not None
    assert found[0] == "master"
    assert diff_size(root, cfg()) == (4, 1)
    git(root, "branch", "-D", "master")
    fallback = merge_base(root, cfg())
    assert fallback is not None
    assert fallback[0] == "main"
    assert diff_size(root, cfg()) == (6, 2)


def test_bad_base_skips_with_note(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    config = parse_config('[growth]\nbase = "no-such-branch"\n')
    assert check_diff(root, config)[0] == []
    assert check_diff(root, config)[1] is not None
