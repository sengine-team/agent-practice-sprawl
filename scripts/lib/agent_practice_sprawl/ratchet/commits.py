"""Which commit a saved baseline describes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import BASELINE_NAME, BASELINE_PATH
from agent_practice_sprawl.names import PREVIOUS_RELEASES
from agent_practice_sprawl.readers.gitcalls import Deadline, run_git

if TYPE_CHECKING:
    from pathlib import Path
PREVIOUS_BASELINES: Final = tuple(
    f"{state}/{BASELINE_NAME}" for _, state in PREVIOUS_RELEASES
)
"""Where earlier releases kept the baseline."""


def snapshot_commit(root: Path) -> str | None:
    """The commit matching this checkout's files, disregarding the baseline."""
    budget = Deadline()
    commit = blob(root, "HEAD^{commit}", budget)
    if commit is None:
        return None
    changed = run_git(
        root,
        "diff",
        "--name-only",
        "--no-renames",
        "--relative",
        "-z",
        commit,
        "--",
        ".",
        deadline=budget,
    )
    untracked = run_git(
        root,
        "ls-files",
        "--others",
        "--exclude-standard",
        "-z",
        "--",
        ".",
        deadline=budget,
    )
    baseline = BASELINE_PATH.as_posix().encode()
    if changed is None or untracked is None:
        return None
    return (
        commit if set((changed + untracked).split(b"\0")) <= {b"", baseline} else None
    )


def baseline_commit(root: Path, deadline: Deadline | None = None) -> str | None:
    """The last commit that changed the baseline's content, or None.

    A check writes the baseline and it is committed with the work it
    measured, so its identities name the paths of that commit. A commit that
    only moved the file from an earlier release's location measured nothing,
    so history is followed past it. None when no commit changed it, or when
    the file now differs from that commit's: a later check already rewrote it
    for the moves it saw.
    """
    budget = Deadline() if deadline is None else deadline
    found = _content_commit(root, budget)
    if found is None:
        return None
    commit, then = found
    old = blob(root, f"{commit}:./{then}", budget)
    now = run_git(root, "hash-object", "--", BASELINE_PATH.as_posix(), deadline=budget)
    if old is None or now is None or old != now.decode().strip():
        return None
    return commit


def _content_commit(root: Path, budget: Deadline) -> tuple[str, str] | None:
    """The newest commit that changed the baseline's content, with its path then.

    Each earlier location is followed at most once, so this reads a few
    commits however long the history is.
    """
    path = BASELINE_PATH.as_posix()
    commit = _last_commit(root, "HEAD", path, budget)
    for _ in range(len(PREVIOUS_BASELINES) + 1):
        if commit is None:
            return None
        before = _moved_from(root, commit, path, budget)
        if before is None:
            return commit, path
        found = _last_commit(root, f"{commit}^", before, budget)
        if found is None:
            return commit, path
        commit, path = found, before
    # More hops than known locations means the moves loop; keep the last commit found.
    return None if commit is None else (commit, path)


def _moved_from(root: Path, commit: str, path: str, budget: Deadline) -> str | None:
    """The earlier baseline location ``commit`` only renamed to ``path``, if any."""
    now = blob(root, f"{commit}:./{path}", budget)
    for old in PREVIOUS_BASELINES:
        if old == path or blob(root, f"{commit}:./{old}", budget) is not None:
            continue
        if now is not None and blob(root, f"{commit}^:./{old}", budget) == now:
            return old
    return None


def _last_commit(root: Path, start: str, path: str, budget: Deadline) -> str | None:
    out = run_git(root, "log", "-1", "--format=%H", start, "--", path, deadline=budget)
    commit = "" if out is None else out.decode().strip()
    return commit or None


def blob(root: Path, spec: str, budget: Deadline) -> str | None:
    out = run_git(root, "rev-parse", "--verify", "--quiet", spec, deadline=budget)
    return None if out is None else out.decode().strip() or None
