"""Stream blobs from ``git cat-file --batch`` into files under a folder.

Split from ``farm`` so the git process handling sits apart from choosing which
files to copy. Git runs with lazy fetch off, so a blob a partial clone does not
hold is reported as absent instead of being fetched into the scanned repo.
"""

from __future__ import annotations

import errno
import subprocess
import sys
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.portfolio.tools.repo_git import GIT_TIMEOUT, git_environ

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True)
class Blob:
    sha: str
    path: str
    size: int


def _feed(process: subprocess.Popen[bytes], blobs: list[Blob]) -> None:
    """Write the object names to ``git cat-file --batch``, then close its input."""
    try:
        if process.stdin is not None:
            process.stdin.write("".join(f"{b.sha}\n" for b in blobs).encode())
            process.stdin.close()
    except OSError:
        return  # git was killed; the reader reports the timeout


class Absent:
    """The answer for an object git does not have."""


ABSENT: Final = Absent()


def _read_blob(process: subprocess.Popen[bytes]) -> bytes | Absent | None:
    """Read one ``cat-file --batch`` answer, or ``None`` at a bad or short one."""
    out = process.stdout
    if out is None:
        return None
    header = out.readline().split()
    if len(header) == 2 and header[1] == b"missing":
        return ABSENT
    if len(header) != 3 or header[1] != b"blob" or not header[2].isdigit():
        return None
    size = int(header[2])
    content = out.read(size)
    out.read(1)
    return content if len(content) == size else None


@dataclass(frozen=True)
class Streamed:
    failure: str | None = None
    """Why the repo could not be copied; ``None`` when it was."""
    unwritten: tuple[str, ...] = ()
    """Paths left out because their names are too long to write."""
    absent: tuple[str, ...] = ()
    """Paths left out because their blobs are not present locally."""


_WIN_FILENAME_EXCED_RANGE: Final = 206
_WIN_PATH_TOO_LONG: Final = frozenset({2, 3, 87, 123, _WIN_FILENAME_EXCED_RANGE})
_WIN_CRT_PATH_ERRNOS: Final = frozenset({errno.ENOENT, errno.EINVAL})
_WIN_MAX_COMPONENT: Final = 255
_WIN_MAX_PATH: Final = 260


def _too_long_for_windows(target: Path) -> bool:
    return len(str(target)) >= _WIN_MAX_PATH or any(
        len(part) > _WIN_MAX_COMPONENT for part in target.parts
    )


def _name_too_long(
    target: Path, error: OSError, *, platform: str | None = None
) -> bool:
    """True when ``error`` is a filename or path-length limit on POSIX or Windows.

    Python's ``open()`` on Windows calls the C runtime ``_wopen()``, which sets
    ``errno`` (``ENOENT`` or ``EINVAL``) and leaves ``winerror`` as ``None``.
    """
    if error.errno == errno.ENAMETOOLONG:
        return True
    winerror: object = getattr(error, "winerror", None)
    if winerror == _WIN_FILENAME_EXCED_RANGE:
        return True
    if not _too_long_for_windows(target):
        return False
    if winerror in _WIN_PATH_TOO_LONG:
        return True
    active = sys.platform if platform is None else platform
    return (
        winerror is None and active == "win32" and error.errno in _WIN_CRT_PATH_ERRNOS
    )


def _write_blob(target: Path, content: bytes) -> OSError | None:
    """Write one farm file; return the error instead of raising it."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    except OSError as error:
        return error
    return None


def stream(repo: Path, blobs: list[Blob], base: Path) -> Streamed:
    """Write the blobs under ``base`` with ``git cat-file --batch``.

    A file whose name is too long to write is left out and named; any other
    read or write failure stops the repo.
    """
    try:
        process = subprocess.Popen(
            ["git", "cat-file", "--batch"],
            cwd=repo,
            env=git_environ(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        return Streamed(f"git: could not run ({error.strerror or error})")
    timer = threading.Timer(GIT_TIMEOUT, process.kill)
    timer.start()
    writer = threading.Thread(target=_feed, args=(process, blobs), daemon=True)
    writer.start()
    unwritten: list[str] = []
    absent: list[str] = []
    try:
        for blob in blobs:
            content = _read_blob(process)
            if content is None:
                return Streamed(
                    f"git cat-file: timeout or short read after {GIT_TIMEOUT:g}s"
                )
            if isinstance(content, Absent):
                absent.append(blob.path)
                continue
            target = base / blob.path
            error = _write_blob(target, content)
            if error is not None and not _name_too_long(target, error):
                return Streamed(
                    f"could not write {blob.path}: {error.strerror or error}"
                )
            if error is not None:
                unwritten.append(blob.path)
    finally:
        timer.cancel()
        process.kill()
        writer.join()
        process.wait()
    return Streamed(None, tuple(unwritten), tuple(absent))
