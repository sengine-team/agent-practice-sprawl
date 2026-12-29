"""Which files git sees renamed since a commit, untracked moves included.

``moves.moves_since_baseline`` reads the baseline's commit and passes it
here. Untracked files are added to a copy of the index, so the repo's own
index is never touched.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Final, NamedTuple

from agent_practice_sprawl.readers.gitcalls import Deadline, git_result, run_git

SKIPPED_DETAIL: Final = (
    "git skipped inexact rename detection, too many files changed since the "
    "baseline's commit; a moved file with edits may show as new. "
    "Raise git's diff.renameLimit."
)
SKIPPED_MARK: Final = b"rename detection was skipped"


def _parse_renames(out: bytes) -> dict[str, str]:
    """Read ``git diff --name-status -z`` output into old path -> new path."""
    fields = [raw.decode("utf-8", errors="replace") for raw in out.split(b"\0")]
    renames: dict[str, str] = {}
    i = 0
    while i < len(fields) and fields[i]:
        status = fields[i]
        if status[0] in "RC":
            if status[0] == "R" and i + 2 < len(fields):
                renames[fields[i + 1]] = fields[i + 2]
            i += 3
        else:
            i += 2
    return renames


def _index_with(
    root: Path, untracked: bytes, folder: Path, deadline: Deadline
) -> Path | None:
    """A copy of the repo's index in ``folder`` with ``untracked`` added as
    intent-to-add, or None when git cannot make one."""
    index = run_git(root, "rev-parse", "--git-path", "index", deadline=deadline)
    if index is None:
        return None
    copy = folder / "index"
    try:
        shutil.copyfile(root / index.decode().strip(), copy)
    except OSError:
        return None
    add = ("add", "-N", "--pathspec-from-file=-", "--pathspec-file-nul")
    env = {"GIT_INDEX_FILE": str(copy)}
    added = run_git(root, *add, deadline=deadline, extra_env=env, given=untracked)
    return None if added is None else copy


class Renamed(NamedTuple):
    renames: dict[str, str]
    """Old path -> new path."""
    skipped: bool
    """git skipped inexact rename detection: too many files changed."""


def renamed_since(root: Path, commit: str, deadline: Deadline | None = None) -> Renamed:
    """Map old path to new path for files git sees renamed since ``commit``.

    Committed, staged, unstaged and untracked moves all count, with git's
    default 50% similarity, so a move with small edits counts too. Untracked
    files are added to a copy of the index, so the repo's own index is not
    touched; when no copy can be made, untracked moves are not seen. Paths
    are relative to ``root``. Any git failure, such as a repo with no
    commits, gives no renames.
    """
    budget = Deadline() if deadline is None else deadline
    diff = ("diff", "-M", "--relative", "--name-status", "-z", commit, "--")
    untracked = run_git(
        root, "ls-files", "-o", "--exclude-standard", "-z", deadline=budget
    )
    with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-moves-") as folder:
        index = (
            _index_with(root, untracked, Path(folder), budget) if untracked else None
        )
        env = {} if index is None else {"GIT_INDEX_FILE": str(index)}
        done = git_result(root, diff, budget, extra_env=env)
    if done is None or done.returncode != 0:
        return Renamed({}, skipped=False)
    return Renamed(_parse_renames(done.stdout), SKIPPED_MARK in done.stderr)
