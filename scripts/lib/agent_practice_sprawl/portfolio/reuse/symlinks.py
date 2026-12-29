"""Read the symlinks a repo commits at ``HEAD``, with each one's target text.

The links are listed with ``git ls-tree`` and their blobs read through one
``git cat-file --batch`` process, so the working tree is never read.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.portfolio.tools.repo_git import (
    GIT_TIMEOUT,
    git_environ,
    run_git,
)
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.readers.tools import time_left

if TYPE_CHECKING:
    from pathlib import Path


SYMLINK_MODE: Final = "120000"


def _symlinks(repo: Path) -> list[tuple[str, str]] | ToolResult:
    """Each symlink committed at ``HEAD`` as ``(path, blob)``."""
    result = run_git(("ls-tree", "-r", "-z", "HEAD"), repo)
    if not result.ok:
        return result
    found: list[tuple[str, str]] = []
    for entry in result.stdout.split("\0"):
        head, _, path = entry.partition("\t")
        fields = head.split()
        if len(fields) == 3 and fields[0] == SYMLINK_MODE:
            found.append((path, fields[2]))
    return found


def _parse_batch(data: bytes, shas: list[str]) -> dict[str, str] | None:
    """Read ``git cat-file --batch`` answers for ``shas``, or ``None`` if malformed.

    A blob git does not have (a partial clone's, with lazy fetch off) is left
    out of the result.
    """
    texts: dict[str, str] = {}
    position = 0
    for sha in shas:
        end = data.find(b"\n", position)
        header = data[position:end].split() if end >= 0 else []
        if len(header) == 2 and header[1] == b"missing":
            position = end + 1
            continue
        if len(header) != 3 or header[1] != b"blob" or not header[2].isdigit():
            return None
        size = int(header[2])
        body = data[end + 1 : end + 1 + size]
        if len(body) != size:
            return None
        texts[sha] = body.decode("utf-8", errors="replace")
        position = end + 1 + size + 1
    return texts


def _read_blobs(repo: Path, shas: list[str]) -> dict[str, str] | ToolResult:
    """The text of each blob, from one ``git cat-file --batch`` process."""
    if not shas:
        return {}
    limit = time_left(GIT_TIMEOUT)
    if limit <= 0:
        return failed("git: timeout, no time left in the source's slice")
    try:
        done = subprocess.run(
            ["git", "cat-file", "--batch"],
            cwd=repo,
            env=git_environ(),
            input=("\n".join(shas) + "\n").encode(),
            capture_output=True,
            timeout=limit,
            check=False,
        )
    except FileNotFoundError:
        return failed("git: not found")
    except subprocess.TimeoutExpired:
        return failed(f"git: timeout after {limit:g}s")
    except OSError as exc:
        return failed(f"git: could not run ({exc.strerror or exc})")
    texts = _parse_batch(done.stdout, shas) if done.returncode == 0 else None
    return texts if texts is not None else failed("git cat-file: unreadable output")


def committed_symlinks(repo: Path) -> list[tuple[str, str | None]] | ToolResult:
    """Each symlink committed at ``HEAD`` as ``(path, target text)``, or git's failure.

    The text is ``None`` when the link's blob is not present locally.
    """
    listed = _symlinks(repo)
    if isinstance(listed, ToolResult):
        return listed
    texts = _read_blobs(repo, sorted({blob for _, blob in listed}))
    if isinstance(texts, ToolResult):
        return texts
    return [(path, texts.get(blob)) for path, blob in listed]
