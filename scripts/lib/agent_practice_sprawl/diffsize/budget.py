"""Warn when the branch's diff against its merge base is too big to review.

The whole-branch figure only warns and is not ratcheted. The helpers here
also measure the change between two working-tree snapshots, for the Stop hook.
"""

from __future__ import annotations

import math
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.diffsize.orphans import (
    INDEX_OWNER_PREFIX,
    spawn_orphan_cleanup,
)
from agent_practice_sprawl.diffsize.scratch import scratch_dir
from agent_practice_sprawl.diffsize.trees import (
    git_output,
    index_line,
    numstat_size,
    seed_index,
)
from agent_practice_sprawl.findings import Finding

if TYPE_CHECKING:
    from agent_practice_sprawl.config import Config

DIFF_NOTE_KEY: Final = "diff_size_note"
WARN_LINES: Final = 400
WARN_FILES: Final = 20
FAIL_LINES: Final = 1000
UNTRACKED_CAP: Final = 1 << 30


def untracked_paths(root: Path, deadline: float = math.inf) -> list[str] | None:
    """Return untracked, not ignored paths, or None when git fails."""
    out = git_output(
        root, "ls-files", "-o", "--exclude-standard", "-z", deadline=deadline
    )
    return None if out is None else [name for name in out.split("\0") if name]


def untracked_bytes(
    root: Path, limit: int = UNTRACKED_CAP, deadline: float = math.inf
) -> int | None:
    """Return the size of untracked, not ignored files, or None when git fails.

    Counting stops once the total passes ``limit``. Symlinks count their own
    size, not their target's.
    """
    names = untracked_paths(root, deadline)
    if names is None:
        return None
    total = 0
    for name in names:
        try:
            total += (root / name).lstat().st_size
        except OSError:
            continue
        if total > limit:
            break
    return total


def untracked_note(root: Path, deadline: float = math.inf) -> str | None:
    """Return why a snapshot is skipped for too many untracked bytes, else None."""
    size = untracked_bytes(root, UNTRACKED_CAP, deadline)
    if size is None or size <= UNTRACKED_CAP:
        return None
    return (
        f"more than {UNTRACKED_CAP >> 20} MiB of untracked files that are not "
        "ignored; add them to .gitignore or commit them"
    )


def diff_size(
    root: Path, cfg: Config, base: str, deadline: float = math.inf
) -> tuple[int, int] | None:
    """Return lines and files changed since the commit ``base``, or None when
    the diff cannot be read.

    A temporary index lists each untracked path as the empty blob, so git
    hashes working-tree files in memory and writes no object at all. The real
    index and object store are left alone; only the temporary index is written.
    """
    spawn_orphan_cleanup()
    names = untracked_paths(root, deadline)
    if names is None:
        return None
    with tempfile.TemporaryDirectory(
        prefix=f"{INDEX_OWNER_PREFIX}{os.getpid()}-", dir=scratch_dir()
    ) as tmp:
        index = Path(tmp) / "index"
        env = {"GIT_INDEX_FILE": str(index), "GIT_OPTIONAL_LOCKS": "0"}
        if not seed_index(root, index, env, deadline):
            return None
        records = [r for n in names if (r := index_line(root, n, deadline))]
        info = git_output(
            root, "update-index", "--add", "-z", "--index-info",
            extra_env=env, deadline=deadline, stdin="".join(f"{r}\0" for r in records),
        )  # fmt: skip
        if info is None:
            return None
        out = git_output(
            root, "diff", "--numstat", "-M", "-z", base, extra_env=env, deadline=deadline
        )  # fmt: skip
    return None if out is None else numstat_size(out, cfg)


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
    if base is not None and (note := untracked_note(root)) is not None:
        return [], f"diff size check skipped: {note}"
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
