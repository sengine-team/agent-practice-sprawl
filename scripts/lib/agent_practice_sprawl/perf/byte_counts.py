"""Total the size of a ``bytes`` budget's ``paths`` globs.

Symlinks are never followed, each file counts once by ``(st_dev, st_ino)``, and
a path that is missing, unreadable or matches no file is unavailable, so a lost
drive never reads as a smaller total.
"""

from __future__ import annotations

import glob
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

from agent_practice_sprawl.readers.tool_result import ToolResult, failed

if TYPE_CHECKING:
    from collections.abc import Iterator

    from agent_practice_sprawl.config.perf import PerfBudget


def _anchor(pattern: str) -> Path:
    """Return the longest leading folder of ``pattern`` that has no wildcard."""
    parts: list[str] = []
    for part in Path(pattern).parts:
        if glob.has_magic(part):
            break
        parts.append(part)
    return Path(*parts) if parts else Path()


def _candidate_files(anchor: Path, errors: list[OSError]) -> Iterator[Path]:
    """Yield regular files under ``anchor`` without following any symlink.

    A folder that cannot be read is appended to ``errors``.
    """
    if anchor.is_symlink():
        return
    if anchor.is_file():
        yield anchor
        return
    for folder, _dirs, names in os.walk(
        anchor, followlinks=False, onerror=errors.append
    ):
        for name in names:
            yield Path(folder) / name


def _selected(file: Path, anchor: Path, pattern: re.Pattern[str]) -> bool:
    """True when ``file``, or a folder above it inside ``anchor``, matches."""
    candidates = [file, *(p for p in file.parents if anchor in (p, *p.parents))]
    return any(pattern.fullmatch(str(p)) for p in candidates)


def _glob_bytes(
    full: str, seen: set[tuple[int, int]], errors: list[OSError]
) -> tuple[int, int]:
    """Return ``(files matched, new bytes)`` for one glob, counting each inode once.

    A file that vanishes between the walk and its ``lstat`` is skipped.
    """
    pattern = re.compile(glob.translate(full, recursive=True, include_hidden=True))
    anchor = _anchor(full)
    matched = total = 0
    for file in _candidate_files(anchor, errors):
        if file.is_symlink() or not _selected(file, anchor, pattern):
            continue
        try:
            info = file.lstat()
        except FileNotFoundError:
            continue
        matched += 1
        if (info.st_dev, info.st_ino) not in seen:
            seen.add((info.st_dev, info.st_ino))
            total += info.st_size
    return matched, total


def measure_bytes(root: Path, b: PerfBudget) -> dict[str, float] | ToolResult:
    """Total the size of ``b.paths``. A path that is missing, unreadable or
    matches no file is unavailable, so a lost drive never reads as a smaller total."""
    seen: set[tuple[int, int]] = set()
    total = 0
    for given in b.paths:
        full = given if Path(given).is_absolute() else str(root / given)
        errors: list[OSError] = []
        try:
            matched, added = _glob_bytes(full, seen, errors)
        except OSError as error:
            return failed(f"{given}: {error.strerror or error}")
        if errors:
            return failed(
                f"{given}: cannot read {errors[0].filename}: {errors[0].strerror}"
            )
        if matched == 0:
            return failed(f"{given}: matches no files")
        total += added
    return {b.name: float(total)}
