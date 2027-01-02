"""diff_size stores nothing: bounded storage, parity with the snapshot path,
deadline, kill -9, leftover cleanup and the untracked-bytes cap."""

from __future__ import annotations

import hashlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.diffsize import (
    budget,
    budget as diffsize,
    orphans,
    scratch as scratch_folders,
    since_pass,
)
from agent_practice_sprawl.diffsize.trees import (
    ObjectStore,
    diff_between,
    snapshot_tree,
)
from test_diffsize import add_lines, cfg, git, make_repo

if TYPE_CHECKING:
    from collections.abc import Callable

    from agent_practice_sprawl.config import Config


@pytest.fixture
def scratch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "scratch"
    folder.mkdir()
    monkeypatch.setenv("TMPDIR", str(folder))
    monkeypatch.setattr(orphans, "scratch_candidates", tuple)
    monkeypatch.setattr(scratch_folders, "scratch_candidates", tuple)
    return folder


def _object_files(root: Path) -> dict[str, int]:
    folder = root / ".git" / "objects"
    return {str(p): p.stat().st_size for p in folder.rglob("*") if p.is_file()}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_large_untracked_file_writes_no_objects(
    tmp_path: Path, scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    with (root / "big.bin").open("wb") as handle:
        handle.truncate(50 * 1024 * 1024)
    add_lines(root, "a.txt", 3)
    objects, index = _object_files(root), _sha(root / ".git" / "index")
    made: list[str] = []
    real_mkdtemp = tempfile.mkdtemp

    def spy(*args: str | None, **kwargs: str | None) -> str:
        made.append(real_mkdtemp(*args, **kwargs))  # pyright: ignore[reportArgumentType, reportCallIssue]
        return made[-1]

    monkeypatch.setattr(tempfile, "mkdtemp", spy)
    assert diffsize.diff_size(root, cfg(), "main") == (3, 2)
    assert len(made) == 1
    assert list(scratch.iterdir()) == []
    assert _object_files(root) == objects
    assert _oracle(root, cfg(), "main", tmp_path / "oracle") == (3, 2)
    assert list(scratch.iterdir()) == []
    assert _object_files(root) == objects
    assert _sha(root / ".git" / "index") == index


def _oracle(root: Path, config: Config, base: str, objects: Path) -> tuple[int, int] | None:  # fmt: skip
    tree = snapshot_tree(root, ObjectStore(objects))
    assert tree is not None
    return diff_between(root, config, base, tree, ObjectStore(objects))


def _big(root: Path) -> None:
    (root / "big.py").write_text("".join(f"l{i}\n" for i in range(60)), "utf-8")


def _modified(root: Path) -> None:
    add_lines(root, "seed.txt", 4)


def _deleted(root: Path) -> None:
    (root / "seed.txt").unlink()


def _untracked(root: Path) -> None:
    add_lines(root, "new.txt", 5)


def _ignored(root: Path) -> None:
    (root / ".gitignore").write_text("*.ign\n", "utf-8")
    add_lines(root, "x.ign", 50)


def _rename(root: Path) -> None:
    (root / "big.py").rename(root / "moved.py")


def _rename_edit(root: Path) -> None:
    _rename(root)
    with (root / "moved.py").open("a", encoding="utf-8") as handle:
        handle.write("extra\n")


def _replace_deleted(root: Path) -> None:
    text = (root / "big.py").read_text("utf-8")
    (root / "big.py").unlink()
    (root / "reborn.py").write_text(text, "utf-8")


def _binary(root: Path) -> None:
    (root / "b.bin").write_bytes(b"\0\1\2" * 50)


def _exclusions(root: Path) -> None:
    add_lines(root, "uv.lock", 80)
    (root / "gen").mkdir()
    add_lines(root, "gen/o.txt", 80)
    (root / "vendor").mkdir()
    add_lines(root, "vendor/v.txt", 80)
    (root / ".agent-practice-sprawl").mkdir()
    add_lines(root, ".agent-practice-sprawl/b.json", 80)
    add_lines(root, "kept.txt", 2)


def _symlink(root: Path) -> None:
    (root / "link").symlink_to("big.py")


def _exec_bit(root: Path) -> None:
    (root / "big.py").chmod(0o755)


def _submodule(root: Path) -> None:
    sub = root.parent / "sub"
    make_repo(sub)
    git(
        root,
        "-c",
        "protocol.file.allow=always",
        "submodule",
        "add",
        "-q",
        str(sub),
        "sub",
    )
    git(sub, "commit", "-q", "--allow-empty", "-m", "moved")
    git(root / "sub", "pull", "-q", str(sub), "feature")


def _nested_repo(root: Path) -> None:
    make_repo(root / "inner")


FIXTURES: dict[str, Callable[[Path], None]] = {
    "modified": _modified,
    "deleted": _deleted,
    "untracked": _untracked,
    "ignored": _ignored,
    "rename": _rename,
    "rename-edit": _rename_edit,
    "untracked-replaces-deleted": _replace_deleted,
    "binary": _binary,
    "exclusions": _exclusions,
    "symlink": _symlink,
    "exec-bit": _exec_bit,
    "submodule": _submodule,
    "nested-repo": _nested_repo,
}


@pytest.mark.parametrize("name", sorted(FIXTURES))
def test_matches_the_snapshot_path(tmp_path: Path, scratch: Path, name: str) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    _big(root)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "big")
    FIXTURES[name](root)
    config = parse_config('[growth]\ngenerated = ["gen/**"]\nvendor = ["vendor/**"]\n')
    expected = _oracle(root, config, "main", tmp_path / "oracle")
    assert diffsize.diff_size(root, config, "main") == expected
    assert list(scratch.iterdir()) == []


def test_repo_without_commits_matches(tmp_path: Path, scratch: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    add_lines(root, "a.txt", 2)
    empty = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
    git(root, "hash-object", "-t", "tree", "-w", "/dev/null")
    expected = _oracle(root, cfg(), empty, tmp_path / "oracle")
    assert diffsize.diff_size(root, cfg(), empty) == expected == (2, 1)
    assert list(scratch.iterdir()) == []


def test_tiny_deadline_returns_none_and_leaves_nothing(tmp_path: Path, scratch: Path) -> None:  # fmt: skip
    root = tmp_path / "repo"
    make_repo(root)
    add_lines(root, "a.txt", 3)
    assert diffsize.diff_size(root, cfg(), "main", time.monotonic() - 1) is None
    assert list(scratch.iterdir()) == []


def _capture_cleanups(
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[list[str], subprocess.Popen[bytes]]]:
    started: list[tuple[list[str], subprocess.Popen[bytes]]] = []
    real = subprocess.Popen

    def spy(argv: list[str], **kw: object) -> subprocess.Popen[bytes]:
        proc: subprocess.Popen[bytes] = real(argv, **kw)  # pyright: ignore[reportCallIssue, reportArgumentType, reportUnknownVariableType]
        if argv[0] == sys.executable:
            assert kw["start_new_session"] is True
            started.append((argv, proc))
        return proc

    monkeypatch.setattr(subprocess, "Popen", spy)
    return started


@pytest.mark.skipif(os.name != "posix", reason="kills with SIGKILL")
def test_kill_9_leaves_no_objects_and_the_next_run_reclaims(
    tmp_path: Path, scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    for i in range(10):
        add_lines(root, f"f{i}.txt", 1)
    code = (
        "import sys; from pathlib import Path; "
        "from agent_practice_sprawl.diffsize import budget; "
        "from agent_practice_sprawl.config import parse_config; "
        "real = budget.seed_index\n"
        "def pause(r, idx, env, dl):\n"
        "    ok = real(r, idx, env, dl)\n"
        "    sys.stdout.write('ready\\n'); sys.stdout.flush(); sys.stdin.read()\n"
        "    return ok\n"
        "budget.seed_index = pause\n"
        "budget.diff_size(Path.cwd(), parse_config(''), 'main')"
    )
    env = {**os.environ, "PYTHONPATH": str(Path(diffsize.__file__).parents[2])}
    proc = subprocess.Popen(
        [sys.executable, "-c", code],
        cwd=root,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    assert proc.stdout is not None
    assert proc.stdout.readline() == b"ready\n"
    proc.send_signal(signal.SIGKILL)
    _ = proc.wait(timeout=10)
    left = list(scratch.iterdir())
    assert left
    assert all(p.name.startswith(orphans.INDEX_OWNER_PREFIX) for p in left)
    assert not any(p.name.startswith(orphans.OBJECTS_PREFIX) for p in left)
    started = _capture_cleanups(monkeypatch)
    _ = diffsize.diff_size(root, cfg(), "main")
    assert len(started) == 1
    assert started[0][1].wait(timeout=10) == 0
    assert list(scratch.iterdir()) == []


def test_cleanup_reclaims_past_1024_entries_oldest_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "scratch"
    folder.mkdir()
    for i in range(1100):
        (folder / f"decoy-{i:04}").mkdir()
    dead = [folder / f"{orphans.OBJECTS_OWNER_PREFIX}{i + 1}-dead" for i in range(40)]
    for path in dead:
        (path / "objects" / "ab").mkdir(parents=True)
    dead.append(folder / f"{orphans.INDEX_OWNER_PREFIX}7-dead")
    dead[-1].mkdir()
    for age, path in enumerate(dead):
        os.utime(path, (1000 + age, 1000 + age))
    removed: list[Path] = []
    real = shutil.rmtree
    monkeypatch.setattr(orphans, "_pid_is_alive", lambda _pid: False)
    monkeypatch.setattr(
        shutil,
        "rmtree",
        lambda p, **kw: (removed.append(Path(p)), real(p, **kw)),
    )
    orphans.cleanup_orphaned_object_dirs(folder)
    assert removed == dead
    assert len(list(folder.iterdir())) == 1100


def test_cleanup_runs_in_a_detached_child(
    tmp_path: Path, scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    orphan = scratch / f"{orphans.OBJECTS_OWNER_PREFIX}999999999-gone"
    orphan.mkdir()
    started = _capture_cleanups(monkeypatch)
    assert diffsize.diff_size(root, cfg(), "main") == (0, 0)
    assert len(started) == 1
    assert started[0][1].wait(timeout=10) == 0
    assert list(scratch.iterdir()) == []


def test_untracked_bytes_over_the_cap_skip_with_a_note(
    tmp_path: Path, scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    add_lines(root, "a.txt", 600)
    assert diffsize.check_diff(root, cfg(), "main")[0] != []
    monkeypatch.setattr(budget, "UNTRACKED_CAP", 100)
    findings, note = diffsize.check_diff(root, cfg(), "main")
    assert findings == []
    assert note is not None
    assert "untracked" in note
    state = tmp_path / "state"
    state.mkdir()
    measured = since_pass.measure(root, cfg(), None, state, time.monotonic() + 30)
    assert measured.snapshot is None
    assert measured.note is not None
    assert "untracked" in measured.note
    assert not (state / since_pass.NEXT_OBJECTS).exists()
    assert list(scratch.iterdir()) == []


def test_since_pass_second_stop_rewrites_no_unchanged_content(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_repo(root)
    (root / "data.bin").write_bytes(os.urandom(2 * 1024 * 1024))
    state = tmp_path / "state"
    state.mkdir()

    def stop(base: str | None) -> str:
        deadline = time.monotonic() + 60
        measured = since_pass.measure(root, cfg(), base, state, deadline)
        assert measured.snapshot is not None
        assert since_pass.promote(root, state, measured.snapshot, deadline) is None
        return measured.snapshot

    def inodes() -> dict[str, int]:
        kept = state / since_pass.OBJECTS
        return {p.name: p.stat().st_ino for p in kept.glob("??/*")}

    first = stop(None)
    before = inodes()
    assert stop(first) == first
    assert inodes() == before
