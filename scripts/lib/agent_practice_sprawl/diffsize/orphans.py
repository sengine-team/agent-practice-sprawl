"""Remove scratch folders whose process is gone."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Final

from agent_practice_sprawl.diffsize.scratch import (
    scratch_candidates,
    scratch_dir,
    writable_dir,
)

OBJECTS_PREFIX: Final = "agent-practice-sprawl-objects-"
OBJECTS_OWNER_PREFIX: Final = f"{OBJECTS_PREFIX}pid-"
INDEX_OWNER_PREFIX: Final = "agent-practice-sprawl-index-pid-"
OWNER_PREFIXES: Final = (OBJECTS_OWNER_PREFIX, INDEX_OWNER_PREFIX)


def _objects_owner_pid(path: Path) -> int | None:
    """Return the owner PID recorded in an object or index folder's name."""
    prefix = next((p for p in OWNER_PREFIXES if path.name.startswith(p)), None)
    if prefix is None:
        return None
    suffix = path.name.removeprefix(prefix)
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


def _dead_object_dirs(folder: Path) -> list[Path]:
    """Return dead-process object and index folders in ``folder``, oldest first.

    Old-format folders have no PID and are left alone. A live or inaccessible
    PID is also left alone, which prefers a harmless leak over racing another
    running check. Symlinks are never followed.
    """
    found: list[tuple[float, Path]] = []
    candidates = (c for p in OWNER_PREFIXES for c in folder.glob(f"{p}*"))
    for candidate in candidates:
        pid = _objects_owner_pid(candidate)
        if pid is None or candidate.is_symlink() or not candidate.is_dir():
            continue
        if _pid_is_alive(pid):
            continue
        try:
            found.append((candidate.lstat().st_mtime, candidate))
        except OSError:
            continue
    return [path for _mtime, path in sorted(found)]


def cleanup_orphaned_object_dirs(folder: Path) -> None:
    """Remove every dead-process object folder in ``folder``, oldest first.

    These folders come from versions that stored a snapshot per check; the
    current check writes none.
    """
    try:
        dead = _dead_object_dirs(folder)
    except OSError:
        return
    for candidate in dead:
        shutil.rmtree(candidate, ignore_errors=True)


def _cleanup_folders() -> list[Path]:
    folders = [scratch_dir(), *scratch_candidates()]
    return list(dict.fromkeys(f for f in folders if writable_dir(f)))


def spawn_orphan_cleanup() -> None:
    """Reclaim leftover object folders in a detached child, off the hook's clock."""
    folders = [f for f in _cleanup_folders() if _dead_object_dirs(f)]
    if not folders:
        return
    package_root = str(Path(__file__).resolve().parents[2])
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        p for p in (package_root, os.environ.get("PYTHONPATH", "")) if p
    )}  # fmt: skip
    code = (
        "import sys; from pathlib import Path; "
        "from agent_practice_sprawl.diffsize.orphans import cleanup_orphaned_object_dirs as c; "
        "[c(Path(a)) for a in sys.argv[1:]]"
    )
    try:
        _ = subprocess.Popen(
            [sys.executable, "-c", code, *map(str, folders)],
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True,
        )  # fmt: skip
    except OSError:
        return
