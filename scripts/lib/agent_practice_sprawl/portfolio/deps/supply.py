"""Weekly check for library files copied into a repo, read with ScanCode from its farm folder.

ScanCode reads the farm folder (the repo's files at ``HEAD``, copied outside
every repo), never the repo itself, and runs locally: nothing leaves the
machine. A tool that is missing or fails gives a ``ToolResult``, never an
exception. Vendored, test and generated files are never read. The advisory
check is in ``osv``.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches
from agent_practice_sprawl.portfolio.tools.repos import LANGUAGES
from agent_practice_sprawl.portfolio.tools.scancache import (
    MAX_SCAN_ERRORS,
    ScanCache,
    Seen,
    blob_sha,
)
from agent_practice_sprawl.portfolio.tools.scanparse import parse_scancode
from agent_practice_sprawl.readers.tool_result import ToolResult, failed, parse_output
from agent_practice_sprawl.readers.tools import run_tool, time_left

if TYPE_CHECKING:
    from collections.abc import Iterator

    from agent_practice_sprawl.config import Config

SCANCODE_ENV: Final = "AGENT_PRACTICE_SPRAWL_SCANCODE"
SCANCODE_VERSION: Final = "32.5.0"
"""Latest release on PyPI when checked, 2026-11-24."""
SCANCODE_DEFAULT: Final = (
    "uvx",
    "--python",
    "3.12",
    "--with",
    "pluggy==1.5.0",
    "--from",
    f"scancode-toolkit=={SCANCODE_VERSION}",
    "scancode",
)
"""``pluggy`` 1.5.0 is pinned because 1.6 and later make ScanCode 32.5.0 fail to
start ("did not find any 'pre_scan' hooks"), checked 2026-11-24."""
SCANCODE_ARGS: Final = (
    "--quiet",
    "-n",
    "4",
    "--copyright",
    "--license",
    "--json-pp",
    "-",
)
BATCH_SIZE: Final = 500
SCANCODE_TIMEOUT: Final = 900.0
UNPARSEABLE_SCANCODE: Final = "scancode: unparseable output"
NO_TIME: Final = "scancode: no time left in this run's budget"


@dataclass(frozen=True)
class CopiedFile:
    path: str
    holders: tuple[str, ...]
    """Copyright holders ScanCode found that ``[reuse] own_copyright`` does not list."""
    licenses: tuple[str, ...]
    """SPDX expressions ScanCode detected in the file."""


@dataclass(frozen=True)
class CopiedScan:
    files: list[CopiedFile]
    """Files that carry a third-party copyright line."""
    unreadable: int = 0
    """Files ScanCode could not read in ``MAX_SCAN_ERRORS`` runs; no longer sent."""


def _source_files(folder: Path, cfg: Config) -> list[str]:
    """Source files in ``folder``, sorted, as POSIX paths.

    Files under the ``[growth]`` vendor, tests and generated globs are left out.
    """
    skipped = (*cfg.vendor, *cfg.tests, *cfg.generated)
    found: list[str] = []
    for current, _dirs, names in os.walk(folder):
        base = Path(current)
        for name in names:
            path = base / name
            if path.suffix not in LANGUAGES or path.is_symlink():
                continue
            relative = path.relative_to(folder).as_posix()
            if not matches(relative, skipped):
                found.append(relative)
    return sorted(found)


def _batches(paths: list[str]) -> Iterator[list[str]]:
    for start in range(0, len(paths), BATCH_SIZE):
        yield paths[start : start + BATCH_SIZE]


def _own(holder: str, own: tuple[str, ...]) -> bool:
    return any(entry.casefold() in holder.casefold() for entry in own if entry)


def _flag(path: str, seen: Seen, cfg: Config) -> CopiedFile | None:
    """The file as copied when it names a holder ``own_copyright`` does not list.

    A license header or mention alone is not enough: only a copyright line
    from someone else marks a file as copied.
    """
    foreign = tuple(h for h in seen.holders if not _own(h, cfg.reuse.own_copyright))
    return CopiedFile(path, foreign, seen.licenses) if foreign else None


def _shas(folder: Path, files: list[str]) -> dict[str, str] | ToolResult:
    shas: dict[str, str] = {}
    for path in files:
        try:
            shas[path] = blob_sha(folder / path)
        except OSError as error:
            return failed(f"could not read {path}: {error.strerror or error}")
    return shas


def _stage(folder: Path, batch: list[str], target: Path) -> None:
    """Put the ``batch`` files of ``folder`` under ``target``, same relative paths.

    Hardlinks where the filesystem allows it, copies otherwise.
    """
    for relative in batch:
        source = folder / relative
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(source, destination)
        except OSError:
            shutil.copy2(source, destination)


def _scan_batch(folder: Path, batch: list[str]) -> dict[str, Seen] | ToolResult:
    """What ScanCode found in the ``batch`` files, by path under ``folder``.

    ScanCode reads only the first file of a ``-- f1 f2 ...`` list, so the batch
    is staged as one folder, ``<fresh dir>/<folder name>``, next to ``folder``
    (outside every repo), and ScanCode scans that folder. The fresh dir is
    removed afterwards.
    """
    try:
        stage = Path(tempfile.mkdtemp(prefix=".scancode-batch-", dir=folder.parent))
    except OSError as error:
        return failed(f"could not stage a scancode batch: {error.strerror or error}")
    try:
        target = stage / folder.name
        try:
            _stage(folder, batch, target)
        except OSError as error:
            return failed(
                f"could not stage a scancode batch: {error.strerror or error}"
            )
        result = run_tool(
            SCANCODE_ENV,
            SCANCODE_DEFAULT,
            [*SCANCODE_ARGS, folder.name],
            stage,
            SCANCODE_TIMEOUT,
        )
        return parse_output(
            result, lambda text: parse_scancode(text, target), UNPARSEABLE_SCANCODE
        )
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def _scan_todo(
    folder: Path, todo: list[str], shas: dict[str, str], cache: ScanCache
) -> ToolResult | None:
    """Scan ``todo`` in batches, saving each to ``cache``; a failure stops the rest.

    A blob ScanCode could not read counts one failure per run, however many
    files hold it.
    """
    failed_now: set[str] = set()
    for batch in _batches(todo):
        if time_left(SCANCODE_TIMEOUT) <= 0:
            return failed(NO_TIME)
        parsed = _scan_batch(folder, batch)
        if isinstance(parsed, ToolResult):
            return parsed
        for path in batch:
            sha = shas[path]
            if path in parsed:
                cache.put(sha, parsed[path])
            elif sha not in failed_now and sha not in cache.entries:
                cache.fail(sha)
                failed_now.add(sha)
        try:
            cache.save()
        except OSError as error:
            return failed(
                f"could not save the scancode cache: {error.strerror or error}"
            )
    return None


def copied_files(
    folder: Path, cfg: Config, cache: ScanCache | None = None
) -> CopiedScan | ToolResult:
    """Files in the farm ``folder`` that carry a third-party copyright line.

    ScanCode (pinned, see ``SCANCODE_VERSION``) reads only the files whose
    blob sha is not in ``cache``, in batches of ``BATCH_SIZE``; each finished
    batch is saved to the cache at once, so a later failure or timeout keeps
    it. A file the report omits or has scan errors for is not cached or
    flagged; it is scanned again next run, up to ``MAX_SCAN_ERRORS`` runs,
    and then only counted in ``CopiedScan.unreadable``. Files under the
    ``[growth]`` vendor, tests and generated globs are never read or flagged,
    and neither are files whose every holder ``[reuse] own_copyright`` lists.
    A failed batch gives its ``ToolResult``, and so does a run whose time
    budget (``tool_deadline``) is spent before a repo is hashed or a batch
    staged. Each batch is scanned as a staged folder (see ``_scan_batch``), so
    ScanCode reads every file in it.
    """
    cache = cache or ScanCache(None, SCANCODE_VERSION)
    if time_left(SCANCODE_TIMEOUT) <= 0:
        return failed(NO_TIME)
    files = _source_files(folder, cfg)
    shas = _shas(folder, files)
    if isinstance(shas, ToolResult):
        return shas
    todo = [path for path in files if cache.wanted(shas[path])]
    stopped = _scan_todo(folder, todo, shas, cache)
    return _result(files, shas, cache, cfg) if stopped is None else stopped


def _result(
    files: list[str], shas: dict[str, str], cache: ScanCache, cfg: Config
) -> CopiedScan:
    flagged: list[CopiedFile] = []
    unreadable = 0
    for path in files:
        seen = cache.entries.get(shas[path])
        found = None if seen is None else _flag(path, seen, cfg)
        if found is not None:
            flagged.append(found)
        unreadable += cache.failures(shas[path]) >= MAX_SCAN_ERRORS
    return CopiedScan(flagged, unreadable)
