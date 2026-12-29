"""How many commits the branch has not pushed."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.readers.tools import time_left

if TYPE_CHECKING:
    from pathlib import Path
GIT_TIMEOUT: Final = 30.0
_SKIP_PREFIX: Final = "unpushed-commits check skipped: "


def _git_text(root: Path, *args: str) -> tuple[int, str] | None:
    """Run git and return (exit code, stdout), or None when it cannot run."""
    limit = time_left(GIT_TIMEOUT)
    if limit <= 0:
        return None
    try:
        done = subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
            timeout=limit,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.returncode, done.stdout.strip()


def _rev_count(root: Path, *args: str) -> int | None:
    done = _git_text(root, "rev-list", "--count", *args)
    if done is None or done[0] != 0:
        return None
    try:
        return int(done[1])
    except ValueError:
        return None


class _Skip(NamedTuple):
    """The unpushed check does not run; ``note`` says why, or None for silence."""

    note: str | None


def _skip_reason(root: Path) -> _Skip | None:
    """Return a skip when the unpushed check cannot run here, else None."""
    head = _git_text(root, "symbolic-ref", "--short", "-q", "HEAD")
    if head is None or head[0] not in (0, 1):
        return _Skip(None)  # git cannot say (not a repo, timeout)
    if head[0] == 1:
        return _Skip(_SKIP_PREFIX + "detached HEAD")
    upstream = _git_text(root, "rev-parse", "--abbrev-ref", "@{upstream}")
    if upstream is None or upstream[0] == 0:
        return None
    remotes = _git_text(root, "remote")
    if remotes is not None and remotes[0] == 0 and not remotes[1]:
        return _Skip(_SKIP_PREFIX + "no remote")
    return _Skip(f"{_SKIP_PREFIX}no upstream for {head[1]}")


def unpushed_problem(root: Path, limit: int) -> tuple[list[str], str | None]:
    """Return the unpushed-commits failures and any skip note."""
    skip = _skip_reason(root)
    if skip is not None:
        return [], skip.note
    count = _rev_count(root, "@{upstream}..HEAD")
    if count is not None and count > limit:
        return [f"{count} unpushed commits (limit {limit})"], None
    return [], None
