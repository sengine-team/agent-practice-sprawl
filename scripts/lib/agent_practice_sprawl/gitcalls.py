"""Run git with one time budget shared by several calls (owner decision 50)."""

from __future__ import annotations

import os
import subprocess
import time
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config

GIT_TIMEOUT: Final = 30.0
"""Seconds for one git call that is not part of a check's shared budget."""
GIT_SECONDS: Final = 10.0
"""Seconds for all of a check's git calls about moves, well below the Stop
hook's 30 s."""
DEFAULT_BASES: Final = ("origin/HEAD", "master", "main")
INHERITED_GIT_VARS: Final = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)
"""Repository-selecting variables a git call never inherits from its caller."""


class Deadline:
    """One time budget shared by several git calls."""

    def __init__(
        self, seconds: float | None = None, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._clock: Callable[[], float] = clock
        self._end: float = clock() + (GIT_SECONDS if seconds is None else seconds)
        self.ran_out: bool = False

    def left(self) -> float:
        """Seconds left, 0 once spent; ``ran_out`` is then True."""
        left = self._end - self._clock()
        if left <= 0:
            self.ran_out = True
        return max(left, 0.0)


def git_result(
    root: Path,
    args: Sequence[str],
    deadline: Deadline,
    *,
    index: Path | None = None,
    given: bytes | None = None,
) -> subprocess.CompletedProcess[bytes] | None:
    """Run git in ``root`` within ``deadline``; None when it could not finish.

    Repository-selecting variables inherited from the caller, such as
    ``GIT_DIR`` in a git hook, are dropped, so git always acts on ``root``.
    """
    seconds = deadline.left()
    if seconds <= 0:
        return None
    env = {k: v for k, v in os.environ.items() if k not in INHERITED_GIT_VARS}
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    try:
        return subprocess.run(
            ["git", "--literal-pathspecs", *args],
            cwd=root,
            input=given,
            capture_output=True,
            check=False,
            timeout=seconds,
            env=env,
        )
    except subprocess.TimeoutExpired:
        deadline.ran_out = True
        return None
    except (OSError, subprocess.SubprocessError):
        return None


def run_git(
    root: Path,
    *args: str,
    deadline: Deadline | None = None,
    index: Path | None = None,
    given: bytes | None = None,
) -> bytes | None:
    """Run git in ``root`` and return stdout, or None on any failure.

    ``deadline`` defaults to ``GIT_TIMEOUT`` for this call alone. ``index``
    stands in for the repo's index file; ``given`` is stdin.
    """
    budget = Deadline(GIT_TIMEOUT) if deadline is None else deadline
    done = git_result(root, args, budget, index=index, given=given)
    return done.stdout if done is not None and done.returncode == 0 else None


def merge_base(
    root: Path, cfg: Config, deadline: Deadline | None = None
) -> tuple[str, str] | None:
    """Return the base branch's name and its merge base with HEAD, or None.

    The base is ``[growth] base``, else the first of ``DEFAULT_BASES`` found.
    ``deadline`` defaults to ``GIT_TIMEOUT`` for all the candidates.
    """
    budget = Deadline(GIT_TIMEOUT) if deadline is None else deadline
    candidates = DEFAULT_BASES if cfg.base is None else (cfg.base,)
    for candidate in candidates:
        out = run_git(root, "merge-base", "HEAD", candidate, deadline=budget)
        sha = "" if out is None else out.decode().strip()
        if sha:
            return candidate, sha
    return None
