from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl import diffsize, hook
from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.diffsize import ObjectStore, diff_between, snapshot_tree
from agent_practice_sprawl.gitcalls import merge_base

if TYPE_CHECKING:
    from agent_practice_sprawl.findings import Finding


def git(root: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            *args,
        ],
        cwd=root,
        check=True,
        capture_output=True,
    )


def make_repo(root: Path) -> None:
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "seed.txt").write_text("seed\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "seed")
    git(root, "switch", "-q", "-c", "feature")


def cfg(mode: str = "observe") -> Config:
    return parse_config(f'[growth]\nmode = "{mode}"\n')


def _base(root: Path, config: Config) -> str | None:
    found = merge_base(root, config)
    return None if found is None else found[1]


def diff_size(root: Path, config: Config) -> tuple[int, int] | None:
    """``diffsize.diff_size`` against the merge base the check would find."""
    base = _base(root, config)
    return None if base is None else diffsize.diff_size(root, config, base)


def check_diff(root: Path, config: Config) -> tuple[list[Finding], str | None]:
    """``diffsize.check_diff`` against the merge base the check would find."""
    return diffsize.check_diff(root, config, _base(root, config))


def add_lines(root: Path, name: str, count: int) -> None:
    (root / name).write_text("x\n" * count, encoding="utf-8")


def test_401_lines_warns(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    add_lines(root, "a.txt", 400)
    assert check_diff(root, cfg())[0] == []
    add_lines(root, "a.txt", 401)
    assert diff_size(root, cfg()) == (401, 1)
    [finding] = check_diff(root, cfg("enforce"))[0]
    assert (finding.kind, finding.severity) == ("diff-size", "warn")


def test_21_files_warns(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    for i in range(20):
        add_lines(root, f"f{i}.txt", 1)
    assert check_diff(root, cfg())[0] == []
    add_lines(root, "f20.txt", 1)
    [finding] = check_diff(root, cfg())[0]
    assert (finding.kind, finding.severity) == ("diff-size", "warn")
    assert "21 files" in finding.detail


def test_whole_branch_figure_only_warns_in_any_mode(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    add_lines(root, "a.txt", 1000)
    assert [f.severity for f in check_diff(root, cfg("enforce"))[0]] == ["warn"]
    add_lines(root, "a.txt", 1001)
    for mode in ("enforce", "observe"):
        [finding] = check_diff(root, cfg(mode))[0]
        assert finding.severity == "warn"
        assert "whole branch" in finding.detail
        assert "does not block" in finding.detail


def test_lockfile_excluded(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    add_lines(root, "uv.lock", 900)
    add_lines(root, "other.lock", 900)
    (root / "gen").mkdir()
    add_lines(root, "gen/out.txt", 900)
    add_lines(root, "real.txt", 5)
    config = parse_config('[growth]\ngenerated = ["gen/**"]\n')
    assert diff_size(root, config) == (5, 1)
    assert check_diff(root, config)[0] == []


def test_vendor_glob_excludes(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    (root / "vendor").mkdir()
    add_lines(root, "vendor/lib.txt", 500)
    add_lines(root, "mine.txt", 2)
    config = parse_config('[growth]\nvendor = ["vendor/**"]\n')
    assert diff_size(root, config) == (2, 1)


def test_binary_counts_zero_lines_one_file(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    (root / "blob.bin").write_bytes(b"\0\1\2" * 100)
    assert diff_size(root, cfg()) == (0, 1)
    git(root, "add", "-A")
    assert diff_size(root, cfg()) == (0, 1)


def test_sprawl_folder_is_not_counted(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    (root / ".agent-practice-sprawl").mkdir()
    add_lines(root, ".agent-practice-sprawl/baseline.json", 900)
    add_lines(root, "mine.txt", 3)
    assert diff_size(root, cfg()) == (3, 1)
    git(root, "add", "-A")
    assert diff_size(root, cfg()) == (3, 1)


def commit_big_file(root: Path) -> None:
    git(root, "switch", "-q", "main")
    (root / "big.py").write_text(
        "".join(f"line {i}\n" for i in range(500)), encoding="utf-8"
    )
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "big")
    git(root, "switch", "-q", "-c", "refactor")


def test_git_mv_only_counts_zero_lines_one_file(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    commit_big_file(root)
    (root / "pkg").mkdir()
    git(root, "mv", "big.py", "pkg/big.py")
    assert diff_size(root, cfg("enforce")) == (0, 1)
    assert check_diff(root, cfg("enforce")) == ([], None)


def test_plain_mv_with_untracked_new_file_counts_zero_lines(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    commit_big_file(root)
    (root / "pkg").mkdir()
    (root / "big.py").rename(root / "pkg" / "big.py")
    assert diff_size(root, cfg("enforce")) == (0, 1)
    assert check_diff(root, cfg("enforce")) == ([], None)


def test_move_plus_edit_counts_only_the_edit(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    commit_big_file(root)
    (root / "pkg").mkdir()
    (root / "big.py").rename(root / "pkg" / "big.py")
    with (root / "pkg" / "big.py").open("a", encoding="utf-8") as handle:
        handle.write("a\nb\nc\n")
    assert diff_size(root, cfg()) == (3, 1)


def test_check_leaves_the_real_index_alone(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    add_lines(root, "staged.txt", 2)
    git(root, "add", "staged.txt")
    add_lines(root, "loose.txt", 3)

    def cached() -> str:
        return subprocess.run(
            ["git", "diff", "--cached"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    before = cached()
    assert diff_size(root, cfg()) == (5, 2)
    assert cached() == before
    assert "loose.txt" not in before


def test_snapshot_tree_and_diff_between(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    objs = tmp_path / "objs"
    first = snapshot_tree(root, objects=objs)
    assert first is not None
    assert snapshot_tree(root, objects=objs) == first
    add_lines(root, "a.txt", 4)
    (root / "blob.bin").write_bytes(b"\0\1")
    second = snapshot_tree(root, objects=objs)
    assert second is not None
    assert second != first
    assert diff_between(root, cfg(), first, second, ObjectStore(objs)) == (4, 2)
    assert diff_between(root, cfg(), first, "nonsense", ObjectStore(objs)) is None


def test_snapshot_tree_without_commits(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    add_lines(root, "a.txt", 2)
    objs = tmp_path / "objs"
    assert snapshot_tree(root, objects=objs) is not None


def test_snapshot_tree_outside_a_repo_is_none(tmp_path: Path) -> None:
    assert snapshot_tree(tmp_path, objects=tmp_path / "o") is None


def run_git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout


def test_snapshot_is_right_when_the_real_index_is_stale(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    (root / "keep.txt").write_text("1\n2\n3\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "keep")
    git(root, "switch", "-q", "-c", "work")
    add_lines(root, "staged.txt", 7)
    git(root, "add", "staged.txt")
    (root / "staged.txt").unlink()
    (root / "keep.txt").write_text("1\nTWO\n3\n", encoding="utf-8")
    add_lines(root, "new.txt", 2)
    before = run_git(root, "diff", "--cached")
    assert diff_size(root, cfg()) == (
        3 + 2,
        2,
    )  # keep.txt is new vs main: 3 lines; new.txt: 2
    assert run_git(root, "diff", "--cached") == before


def test_snapshot_writes_nothing_into_the_repo(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    add_lines(root, "fresh.txt", 9)
    before = run_git(root, "count-objects", "-v")
    assert diff_size(root, cfg()) == (9, 1)
    assert run_git(root, "count-objects", "-v") == before


def test_tree_ids_stay_readable_across_calls(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    objs = tmp_path / "state" / "objs"
    add_lines(root, "a.txt", 3)
    first = snapshot_tree(root, objects=objs)
    add_lines(root, "a.txt", 8)
    second = snapshot_tree(root, objects=objs)
    assert first is not None
    assert second is not None
    assert diff_between(root, cfg(), first, second, ObjectStore(objs)) == (5, 1)
    assert diff_between(root, cfg(), second, first, ObjectStore(objs)) == (5, 1)


def test_inherited_git_variables_are_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    add_lines(root, "a.txt", 4)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "nowhere"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "bogus-index"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    assert "GIT_DIR" in os.environ
    assert diff_size(root, cfg()) == (4, 1)


def test_move_out_of_vendor_into_counted_path(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    git(root, "switch", "-q", "main")
    (root / "vendor").mkdir()
    (root / "vendor" / "lib.py").write_text(
        "".join(f"l{i}\n" for i in range(50)), encoding="utf-8"
    )
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "vendor")
    git(root, "switch", "-q", "-c", "mv")
    (root / "vendor" / "lib.py").rename(root / "lib.py")
    config = parse_config('[growth]\nvendor = ["vendor/**"]\n')
    assert diff_size(root, config) == (0, 1)


@pytest.mark.skipif(os.name != "posix", reason="uses a POSIX Git shim")
@pytest.mark.parametrize(
    "outcome", ["ok", "git-error", "timeout", "sigterm", "sigint", "off-tmp"]
)
def test_branch_diff_removes_temporary_objects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    real_git = shutil.which("git")
    assert real_git is not None
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    objects_record = tmp_path / "objects-path"
    shim = tmp_path / "git"
    shim.write_text(
        "#!/bin/sh\n"
        'case "$1:${GIT_OBJECT_DIRECTORY##*/}" in\n'
        "  write-tree:agent-practice-sprawl-objects-*)\n"
        '    printf "%s" "$GIT_OBJECT_DIRECTORY" > "$OBJECTS_RECORD"\n'
        '    case "$OUTCOME" in\n'
        "      git-error) exit 1 ;;\n"
        "      timeout) exec sleep 30 ;;\n"
        '      sigterm) kill -TERM "$PPID" ;;\n'
        '      sigint) kill -INT "$PPID" ;;\n'
        "    esac ;;\n"
        "esac\n"
        f'exec {shlex.quote(real_git)} "$@"\n',
        encoding="utf-8",
    )
    shim.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    monkeypatch.setenv("TMPDIR", str(scratch))
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.setenv("OBJECTS_RECORD", str(objects_record))
    monkeypatch.setenv("OUTCOME", outcome)
    root = tmp_path / "repo"
    make_repo(root)
    add_lines(root, "new.txt", 1)
    monkeypatch.setenv("PYTHONPATH", str(Path(diffsize.__file__).parents[1]))
    argv = [
        sys.executable,
        "-c",
        "from pathlib import Path; "
        "from agent_practice_sprawl import diffsize; "
        "from agent_practice_sprawl.config import parse_config; "
        "print(diffsize.diff_size(Path.cwd(), parse_config(''), 'HEAD'))",
    ]

    if outcome in {"sigterm", "sigint"}:
        done = subprocess.run(
            argv, cwd=root, check=False, capture_output=True, timeout=10
        )
        signum = signal.SIGTERM if outcome == "sigterm" else signal.SIGINT
        assert done.returncode == 128 + signum
    elif outcome == "off-tmp":
        monkeypatch.setenv("TMPDIR", "/tmp")
        monkeypatch.setattr(diffsize, "SCRATCH_CANDIDATES", (scratch,))
        assert diffsize.diff_size(root, parse_config(""), "HEAD") == (1, 1)
    else:
        ran = hook._run(argv, root, timeout=2)
        if outcome == "timeout":
            assert ran is None
        else:
            assert ran is not None
            assert ran.returncode == 0
            assert ran.stdout.strip() == ("(1, 1)" if outcome == "ok" else "None")
    objects = Path(objects_record.read_text(encoding="utf-8"))
    assert objects.is_relative_to(scratch)
    assert not objects.exists()
    assert list(scratch.iterdir()) == []


def test_diff_size_sweeps_dead_object_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    add_lines(root, "new.txt", 1)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    orphan = scratch / f"{diffsize.OBJECTS_OWNER_PREFIX}12345-abandoned"
    orphan.mkdir()
    monkeypatch.setenv("TMPDIR", str(scratch))
    monkeypatch.setattr(diffsize, "_pid_is_alive", lambda _pid: False)

    assert diffsize.diff_size(root, parse_config(""), "HEAD") == (1, 1)
    assert not orphan.exists()
    assert list(scratch.iterdir()) == []


def test_sweep_skips_live_recent_legacy_and_symlinked_object_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    live = scratch / f"{diffsize.OBJECTS_OWNER_PREFIX}42-current"
    legacy = scratch / f"{diffsize.OBJECTS_PREFIX}old-format"
    target = tmp_path / "target"
    linked = scratch / f"{diffsize.OBJECTS_OWNER_PREFIX}12345-link"
    for folder in (live, legacy, target):
        folder.mkdir()
    linked.symlink_to(target, target_is_directory=True)
    monkeypatch.setattr(diffsize, "_pid_is_alive", lambda pid: pid == 42)

    diffsize.cleanup_orphaned_object_dirs(scratch)

    assert live.exists()
    assert legacy.exists()
    assert linked.is_symlink()
    assert target.exists()


def test_sweep_removes_a_bounded_number_of_dead_object_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    for index in range(diffsize.MAX_ORPHAN_OBJECT_DIRS + 1):
        (scratch / f"{diffsize.OBJECTS_OWNER_PREFIX}{index + 1}-dead").mkdir()
    monkeypatch.setattr(diffsize, "_pid_is_alive", lambda _pid: False)

    diffsize.cleanup_orphaned_object_dirs(scratch)

    assert len(list(scratch.iterdir())) == 1


def test_sweep_scans_a_bounded_number_of_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    for index in range(diffsize.MAX_ORPHAN_OBJECT_SCANS + 1):
        (scratch / f"{diffsize.OBJECTS_OWNER_PREFIX}{index + 1}-dead").mkdir()
    monkeypatch.setattr(diffsize, "_pid_is_alive", lambda _pid: False)

    diffsize.cleanup_orphaned_object_dirs(scratch)

    assert len(list(scratch.iterdir())) == (
        diffsize.MAX_ORPHAN_OBJECT_SCANS - diffsize.MAX_ORPHAN_OBJECT_DIRS + 1
    )


def test_sweep_ignores_an_oversized_pid_field(tmp_path: Path) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    malformed = scratch / f"{diffsize.OBJECTS_OWNER_PREFIX}{'9' * 20}-malformed"
    malformed.mkdir()

    diffsize.cleanup_orphaned_object_dirs(scratch)

    assert malformed.exists()
