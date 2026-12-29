"""Size of the work since the Stop hook's last passing check.

The hook keeps the git tree id of a base snapshot and that tree's objects in
``<state folder>/objects``. Nothing is written into the repo. Each stop takes
one snapshot into a fresh folder (``objects.next``) that reads the kept folder
as an alternate. A later stop diffs the working tree against the base, so a
long lane branch is judged only on what changed since the last pass.

Every git call stops at the caller's deadline. Only a base tree that is
missing from the kept folder falls back to ``HEAD``; any other failure or a
timeout skips the check with a note.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import stat
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.diffsize.budget import (
    FAIL_LINES,
    WARN_FILES,
    WARN_LINES,
    untracked_note,
)
from agent_practice_sprawl.diffsize.trees import (
    ObjectStore,
    diff_between,
    git_output,
    object_env,
    snapshot_tree,
)
from agent_practice_sprawl.findings import Finding

if TYPE_CHECKING:
    from collections.abc import Callable

    from agent_practice_sprawl.config import Config, Severity

OBJECTS: Final = "objects"
NEXT_OBJECTS: Final = "objects.next"
OLD_OBJECTS: Final = "objects.old"
IDENTITY: Final = "since-last-pass"


@dataclass(frozen=True)
class Measured:
    """The outcome of one stop's snapshot and size check."""

    findings: list[Finding] = field(default_factory=list[Finding])
    snapshot: str | None = None
    note: str | None = None
    reset: bool = False


def _alternates(folder: Path) -> list[Path]:
    kept = folder / OBJECTS
    return [kept] if kept.is_dir() else []


def _tree_present(root: Path, tree: str, folder: Path, deadline: float) -> bool | None:
    """True when ``tree`` is readable, False when it is missing, None when git failed."""
    env = object_env(root, folder / NEXT_OBJECTS, _alternates(folder), deadline)
    if env is None:
        return None
    out = git_output(
        root,
        "cat-file",
        "--batch-check",
        extra_env=env,
        deadline=deadline,
        stdin=f"{tree}\n",
    )
    if out is None:
        return None
    if out.strip().endswith(" missing"):
        return False
    return True if " tree " in out else None


def _finding(lines: int, files: int, mode: str) -> list[Finding]:
    if lines <= WARN_LINES and files <= WARN_FILES:
        return []
    severity: Severity = "fail" if mode == "enforce" and lines > FAIL_LINES else "warn"
    detail = (
        f"{lines} changed lines in {files} files since the last passing check "
        f"(warn above {WARN_LINES} lines or {WARN_FILES} files, "
        f"fail above {FAIL_LINES} lines in enforce mode)"
    )
    return [Finding("diff-size", IDENTITY, detail, severity)]


def _base_tree(root: Path, base: str | None, folder: Path, deadline: float) -> str | None:  # fmt: skip
    """The tree to size against, or ``None`` when git could not read ``base``."""
    if base is None:
        return "HEAD"
    present = _tree_present(root, base, folder, deadline)
    if present is None:
        return None
    return base if present else "HEAD"


def _unsized(tree: str, old: str, deadline: float) -> Measured:
    """What to report when the diff gave no size."""
    if time.monotonic() >= deadline:
        return Measured(note="diff-size since-last-pass skipped: out of time")
    if old == "HEAD":
        return Measured(note="diff-size since-last-pass skipped: diff failed")
    # The base tree is there but an object it needs is gone, as after a
    # git gc. Start again from this snapshot.
    return Measured(
        snapshot=tree,
        reset=True,
        note="diff-size since-last-pass: base objects lost, base reset",
    )


def measure(
    root: Path, cfg: Config, base: str | None, folder: Path, deadline: float
) -> Measured:
    """Snapshot the tree into ``objects.next`` and size it against ``base``.

    ``base`` falls back to ``HEAD`` only when it is unset or its tree is missing
    from the kept folder. The snapshot stays in ``objects.next`` until
    ``promote`` or ``discard``.
    """
    discard(folder)
    if (note := untracked_note(root, deadline)) is not None:
        return Measured(note=f"diff-size since-last-pass skipped: {note}")
    fresh, kept = folder / NEXT_OBJECTS, _alternates(folder)
    tree = snapshot_tree(root, objects=fresh, alternates=kept, deadline=deadline)
    if tree is None:
        return Measured(note="diff-size since-last-pass skipped: snapshot failed")
    old = _base_tree(root, base, folder, deadline)
    if old is None:
        return Measured(note="diff-size since-last-pass skipped: base tree unreadable")
    store = ObjectStore(fresh, kept, deadline)
    size = diff_between(root, cfg, old, tree, store)
    if size is None:
        return _unsized(tree, old, deadline)
    return Measured(_finding(*size, cfg.mode), tree)


def _make_writable(
    func: Callable[[str], object], path: str, _exc: BaseException
) -> None:
    try:
        Path(path).chmod(stat.S_IWRITE | stat.S_IREAD)
        func(path)
    except OSError:
        pass


def _rmtree(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        shutil.rmtree(path, onexc=_make_writable)


def discard(folder: Path) -> None:
    """Remove the fresh snapshot folder."""
    _rmtree(folder / NEXT_OBJECTS)


def _reachable(root: Path, tree: str, folder: Path, deadline: float) -> set[str] | None:
    env = object_env(root, folder / NEXT_OBJECTS, _alternates(folder), deadline)
    if env is None:
        return None
    out = git_output(
        root, "rev-list", "--objects", tree, extra_env=env, deadline=deadline
    )
    if out is None:
        return None
    return {line.split(" ", 1)[0] for line in out.splitlines() if line}


def _carry(kept: Path, fresh: Path, wanted: set[str]) -> None:
    """Hard-link the loose objects of ``kept`` that ``wanted`` lists into ``fresh``.

    A link writes no data; ``kept`` stays whole until the swap. A copy is the
    fallback where links fail.
    """
    for path in kept.glob("??/*"):
        oid = path.parent.name + path.name
        target = fresh / path.parent.name / path.name
        if oid in wanted and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(path, target)
            except OSError:
                shutil.copyfile(path, target)


def _swap(folder: Path) -> None:
    """Put ``objects.next`` in place of ``objects``, undoing the first step on failure."""
    kept, old = folder / OBJECTS, folder / OLD_OBJECTS
    _rmtree(old)
    with contextlib.suppress(FileNotFoundError):
        kept.rename(old)
    try:
        (folder / NEXT_OBJECTS).rename(kept)
    except OSError:
        with contextlib.suppress(FileNotFoundError):
            old.rename(kept)
        raise
    _rmtree(old)


def promote(root: Path, folder: Path, tree: str, deadline: float) -> str | None:
    """Make ``objects.next`` the kept folder, holding only ``tree``'s objects.

    The kept folder's objects that ``tree`` needs are copied across, the rest go
    with the old folder. Returns None on success. When git or the file system
    fails it keeps the old folder and returns a note saying why.
    """
    wanted = _reachable(root, tree, folder, deadline)
    if wanted is None:
        discard(folder)
        return "the new base could not be listed; the old base is kept"
    try:
        _carry(folder / OBJECTS, folder / NEXT_OBJECTS, wanted)
        _swap(folder)
    except OSError as error:
        discard(folder)
        return f"the new base could not be stored ({error.strerror or error}); the old base is kept"
    return None
