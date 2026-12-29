"""Run git in a portfolio repo without fetching."""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.readers.tools import run_tool

if TYPE_CHECKING:
    from collections.abc import Collection, Generator, Sequence
    from pathlib import Path

    from agent_practice_sprawl.readers.tool_result import ToolResult
GIT_TIMEOUT: Final = 60.0
GIT_ENV: Final = "AGENT_PRACTICE_SPRAWL_GIT"
LAZY_FETCH_VARIABLE: Final = "GIT_NO_LAZY_FETCH"
"""Set to ``1`` for every git process the scan starts. A partial clone would
otherwise fetch each missing object on first read, writing packs inside the
scanned repo."""


def git_environ() -> dict[str, str]:
    """The environment for a git process: this one's, with lazy fetch off."""
    return {**os.environ, LAZY_FETCH_VARIABLE: "1"}


@contextmanager
def lazy_fetch_off() -> Generator[None]:
    """Run git helpers (``run_tool``, core history) with lazy fetch off.

    ``run_tool`` and ``history.commit_file_sets`` start git with this process's
    environment and take no environment of their own, so the variable is set
    here for the block and put back after. The scan runs on one thread.
    """
    previous = os.environ.get(LAZY_FETCH_VARIABLE)
    os.environ[LAZY_FETCH_VARIABLE] = "1"
    try:
        yield
    finally:
        if previous is None:
            del os.environ[LAZY_FETCH_VARIABLE]
        else:
            os.environ[LAZY_FETCH_VARIABLE] = previous


def run_git(
    args: Sequence[str], cwd: Path, *, ok_codes: Collection[int] = (0,)
) -> ToolResult:
    """Run ``git`` with ``GIT_NO_LAZY_FETCH=1``, so the scan never writes into a repo."""
    with lazy_fetch_off():
        return run_tool(GIT_ENV, ("git",), args, cwd, GIT_TIMEOUT, ok_codes=ok_codes)


def git_line(repo: Path, *args: str) -> str | None:
    """Return git's stdout, or ``None`` when git fails."""
    result = run_git(args, repo)
    return result.stdout.strip() if result.ok else None
