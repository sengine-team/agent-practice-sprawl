"""Warn when the branch's diff against its merge base is too big to review.

The whole-branch figure only warns and is not ratcheted. The helpers here
also measure the change between two working-tree snapshots, for the Stop hook.
"""

from __future__ import annotations

import math
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.gitcalls import INHERITED_GIT_VARS
from agent_practice_sprawl.names import STATE

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator, Mapping, Sequence
    from types import FrameType

    from agent_practice_sprawl.config import Config

DIFF_NOTE_KEY: Final = "diff_size_note"
GIT_TIMEOUT: Final = 30.0
WARN_LINES: Final = 400
WARN_FILES: Final = 20
FAIL_LINES: Final = 1000
SCRATCH_CANDIDATES: Final = (Path("/mnt/build-scratch"), Path("/mnt/scratch"))
OBJECTS_PREFIX: Final = "agent-practice-sprawl-objects-"
OBJECTS_OWNER_PREFIX: Final = f"{OBJECTS_PREFIX}pid-"
MAX_ORPHAN_OBJECT_DIRS: Final = 32
MAX_ORPHAN_OBJECT_SCANS: Final = 1024
LOCK_NAMES: Final = frozenset(
    {
        "uv.lock",
        "Cargo.lock",
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "poetry.lock",
        "Gemfile.lock",
        "composer.lock",
        "go.sum",
    }
)


def git_output(
    root: Path,
    *args: str,
    extra_env: Mapping[str, str] | None = None,
    deadline: float = math.inf,
    stdin: str | None = None,
) -> str | None:
    """Return git's stdout, or None when git fails or runs out of time.

    Repository-selecting variables inherited from the caller are dropped, so git
    always acts on ``root``. ``extra_env`` is added after that. ``deadline`` is a
    ``time.monotonic()`` instant, ``math.inf`` by default; no call outlives it.
    """
    limit = min(GIT_TIMEOUT, deadline - time.monotonic())
    if limit <= 0:
        return None
    env = {k: v for k, v in os.environ.items() if k not in INHERITED_GIT_VARS}
    env.update(extra_env or {})
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=root,
            env=env,
            capture_output=True,
            input=stdin,
            text=True,
            check=False,
            timeout=limit,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def _git_path(root: Path, name: str, deadline: float = math.inf) -> Path | None:
    out = git_output(root, "rev-parse", "--git-path", name, deadline=deadline)
    return root / out.strip() if out and out.strip() else None


def object_env(
    root: Path,
    objects: Path,
    alternates: Sequence[Path] = (),
    deadline: float = math.inf,
) -> dict[str, str] | None:
    """Env that writes new objects into ``objects`` and still reads the repo's own.

    ``alternates`` are further object folders to read, such as a kept snapshot.
    """
    real = _git_path(root, "objects", deadline)
    if real is None:
        return None
    objects.mkdir(parents=True, exist_ok=True)
    return {
        "GIT_OBJECT_DIRECTORY": str(objects),
        "GIT_ALTERNATE_OBJECT_DIRECTORIES": os.pathsep.join(
            str(p) for p in (real, *alternates)
        ),
    }


def _seed_index(
    root: Path, index: Path, env: Mapping[str, str], deadline: float
) -> bool:
    """Fill the temporary index: copy the real one, else read HEAD, else leave it empty.

    Copying keeps the stat data, so ``git add -A`` does not rehash unchanged files.
    """
    real = _git_path(root, "index", deadline)
    if real is not None:
        try:
            shutil.copyfile(real, index)
        except OSError:
            pass
        else:
            return True
    if (
        git_output(root, "rev-parse", "--verify", "-q", "HEAD", deadline=deadline)
        is None
    ):
        return True
    read = git_output(root, "read-tree", "HEAD", extra_env=env, deadline=deadline)
    return read is not None


def _excluded(path: str, cfg: Config) -> bool:
    posix = PurePosixPath(path)
    if posix.parts[:1] == (STATE,):
        return True
    if posix.name in LOCK_NAMES or posix.suffix == ".lock":
        return True
    return matches(path, (*cfg.generated, *cfg.vendor))


def snapshot_tree(
    root: Path,
    *,
    objects: Path,
    alternates: Sequence[Path] = (),
    deadline: float = math.inf,
) -> str | None:
    """Return the git tree id of the working tree as it is now, or None on git failure.

    The tree holds tracked changes plus untracked files that are not ignored. It
    is built in a temporary index seeded from a copy of the real one, so the real
    index is never touched. New objects are written into the ``objects``
    directory, not into the repository, and the tree id stays readable by
    ``diff_between`` with the same ``objects`` folder. ``alternates`` are read
    too, so objects already kept there are not written again. ``deadline`` is a
    ``time.monotonic()`` instant after which the call gives up and returns None.
    """
    base_env = object_env(root, objects, alternates, deadline)
    if base_env is None:
        return None
    with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-index-") as scratch:
        env = {**base_env, "GIT_INDEX_FILE": str(Path(scratch) / "index")}
        if not _seed_index(root, Path(scratch) / "index", env, deadline):
            return None
        if git_output(root, "add", "-A", extra_env=env, deadline=deadline) is None:
            return None
        tree = git_output(root, "write-tree", extra_env=env, deadline=deadline)
    return tree.strip() if tree and tree.strip() else None


def _numstat_entries(out: str) -> Iterator[tuple[str, str, str]]:
    """Yield (added, deleted, new path) from ``git diff --numstat -z`` output."""
    fields = iter(out.split("\0"))
    for head in fields:
        parts = head.split("\t", 2)
        if len(parts) != 3:
            continue
        added, deleted, path = parts
        if not path:
            next(fields, "")
            path = next(fields, "")
        yield added, deleted, path


@dataclass(frozen=True)
class ObjectStore:
    """Where one diff reads and writes git objects, and when it must stop."""

    objects: Path
    alternates: Sequence[Path] = ()
    deadline: float = math.inf


def diff_between(
    root: Path, cfg: Config, old: str, new: str, store: ObjectStore
) -> tuple[int, int] | None:
    """Return changed lines and files between two trees, with rename detection.

    A moved file counts its edited lines only (none for a pure move) and one
    file. Binary files count 0 lines and one file. Lock files, generated and
    vendor paths and the ``.agent-practice-sprawl`` folder are left out. Trees written by
    ``snapshot_tree`` into the same ``objects`` folder can be read here. Returns
    None when git fails or the store's ``deadline`` passes.
    """
    deadline = store.deadline
    env = object_env(root, store.objects, store.alternates, deadline)
    if env is None:
        return None
    out = git_output(
        root,
        "diff",
        "--numstat",
        "-M",
        "-z",
        old,
        new,
        extra_env=env,
        deadline=deadline,
    )
    if out is None:
        return None
    lines = files = 0
    for added, deleted, path in _numstat_entries(out):
        if _excluded(path, cfg):
            continue
        files += 1
        if added.isdigit() and deleted.isdigit():
            lines += int(added) + int(deleted)
    return lines, files


def _writable_dir(path: Path) -> bool:
    return path.is_dir() and os.access(path, os.W_OK | os.X_OK)


def scratch_dir() -> Path:
    """Return a writable directory for large temporary Git objects, off /tmp when possible."""
    candidates: list[Path] = []
    if (env_tmp := os.environ.get("TMPDIR")) and os.path.normpath(env_tmp) != "/tmp":
        candidates.append(Path(env_tmp))
    candidates.extend(SCRATCH_CANDIDATES)
    for candidate in candidates:
        if _writable_dir(candidate):
            return candidate
    return Path(tempfile.gettempdir())


def _objects_owner_pid(path: Path) -> int | None:
    """Return the owner PID recorded in an object folder's name."""
    if not path.name.startswith(OBJECTS_OWNER_PREFIX):
        return None
    suffix = path.name.removeprefix(OBJECTS_OWNER_PREFIX)
    pid, separator, _random = suffix.partition("-")
    if not separator or not pid.isdecimal() or len(pid) > 19:
        return None
    owner = int(pid)
    return owner if owner > 0 else None


def _pid_is_alive(pid: int) -> bool:
    """Return whether ``pid`` still identifies a process we must leave alone."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (OverflowError, PermissionError):
        return True
    return True


def cleanup_orphaned_object_dirs(folder: Path) -> None:
    """Remove up to a bounded number of dead-process object folders in ``folder``.

    Old-format folders have no PID and are left alone. A live or inaccessible
    PID is also left alone, which prefers a harmless leak over racing another
    running check.
    """
    removed: int = 0
    scanned: int = 0
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if (
                    scanned == MAX_ORPHAN_OBJECT_SCANS
                    or removed == MAX_ORPHAN_OBJECT_DIRS
                ):
                    return
                scanned += 1
                if not entry.name.startswith(OBJECTS_PREFIX):
                    continue
                candidate = Path(entry.path)
                pid = _objects_owner_pid(candidate)
                if candidate.is_symlink() or not candidate.is_dir():
                    continue
                if pid is None or _pid_is_alive(pid):
                    continue
                try:
                    shutil.rmtree(candidate)
                except OSError:
                    continue
                removed += 1
    except OSError:
        return


def _terminate(signum: int, _frame: FrameType | None) -> None:
    raise SystemExit(128 + signum)


@contextmanager
def unwind_on_sigterm() -> Generator[None]:
    """Let a terminated or interrupted CLI unwind its temporary directories."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = [
        (signum, signal.getsignal(signum)) for signum in (signal.SIGTERM, signal.SIGINT)
    ]
    changed = [
        (signum, handler)
        for signum, handler in previous
        if handler in (signal.SIG_DFL, signal.default_int_handler)
    ]
    for signum, _handler in changed:
        signal.signal(signum, _terminate)
    try:
        yield
    finally:
        for signum, handler in changed:
            signal.signal(signum, handler)


def diff_size(root: Path, cfg: Config, base: str) -> tuple[int, int] | None:
    """Return lines and files changed since the commit ``base``, or None when
    the diff cannot be read."""
    folder = scratch_dir()
    cleanup_orphaned_object_dirs(folder)
    with (
        unwind_on_sigterm(),
        tempfile.TemporaryDirectory(
            prefix=f"{OBJECTS_OWNER_PREFIX}{os.getpid()}-", dir=folder
        ) as scratch,
    ):
        objects = Path(scratch)
        tree = snapshot_tree(root, objects=objects)
        if tree is None:
            return None
        return diff_between(root, cfg, base, tree, ObjectStore(objects))


def check_diff(
    root: Path, cfg: Config, base: str | None, *, slow: bool = False
) -> tuple[list[Finding], str | None]:
    """Return the diff-size findings and a note when the check was skipped.

    This is the whole-branch figure against ``base``, the merge base the
    caller found (``gitcalls.merge_base``), or None when there is none;
    ``slow`` says git ran out of time looking for it. It
    only warns, in any mode, because a long lane branch is too big by design.
    The Stop hook judges what changed since its last passing check instead.
    """
    if base is None and slow:
        return [], "diff size check skipped: git was slow finding the merge base"
    size = None if base is None else diff_size(root, cfg, base)
    if size is None:
        return [], "diff size check skipped: no merge base or git diff failed"
    lines, files = size
    if lines <= WARN_LINES and files <= WARN_FILES:
        return [], None
    detail = (
        f"{lines} changed lines in {files} files across the whole branch "
        f"against its merge base (warn above {WARN_LINES} lines or "
        f"{WARN_FILES} files); this does not block"
    )
    return [Finding("diff-size", "branch", detail, "warn")], None
