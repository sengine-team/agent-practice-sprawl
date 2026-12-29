"""Check rejected features, boundary commands and repo hygiene."""

from __future__ import annotations

import subprocess
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.checks.pytest_timeout import pytest_timeout_failure
from agent_practice_sprawl.checks.unpushed import unpushed_problem
from agent_practice_sprawl.files import SOURCE_SUFFIXES, listed_files, matches
from agent_practice_sprawl.readers.tools import time_left

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Config
MAX_REASON_CHARS: Final = 200
HYGIENE_NOTE_KEY: Final = "hygiene-note"


def rejected_present(root: Path, cfg: Config) -> dict[str, list[str]]:
    """Map each rejected name to the listed files that still match it.

    Every tracked or untracked-but-not-ignored file counts, tests included.
    Names with no matches are left out.
    """
    files = listed_files(root)
    found: dict[str, list[str]] = {}
    for rejected in cfg.rejected:
        hits = [path for path in files if matches(path, rejected.paths)]
        if hits:
            found[rejected.name] = hits
    return found


def _one_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:MAX_REASON_CHARS]
    return "unknown error"


def run_boundaries(root: Path, cfg: Config, timeout: float = 60) -> dict[str, str]:
    """Run each boundary command and map its name to pass, fail or error.

    Commands run as argv lists with ``root`` as the working directory and no
    shell. A missing executable, a timeout or an OS error is an ``error:``
    result. Each timeout is capped by the thread's ``tool_deadline``; once it
    has passed, the remaining commands are not started. This function never
    raises.
    """
    results: dict[str, str] = {}
    for boundary in cfg.boundaries:
        limit = time_left(timeout)
        if limit <= 0:
            results[boundary.name] = (
                f"error: {boundary.command[0]}: timeout, no time left"
            )
            continue
        try:
            done = subprocess.run(
                list(boundary.command),
                cwd=root,
                capture_output=True,
                check=False,
                timeout=limit,
            )
        except FileNotFoundError:
            results[boundary.name] = f"error: {boundary.command[0]}: not found"
        except subprocess.TimeoutExpired:
            results[boundary.name] = (
                f"error: {boundary.command[0]}: timeout after {limit:g}s"
            )
        except OSError as exc:
            reason = _one_line(exc.strerror or str(exc))
            results[boundary.name] = f"error: {boundary.command[0]}: {reason}"
        else:
            results[boundary.name] = "pass" if done.returncode == 0 else "fail"
    return results


class HygieneResult(NamedTuple):
    """Failed hygiene items, and an info note when a check was skipped."""

    failures: list[str]
    note: str | None


def _root_source_failure(files: list[str], cfg: Config) -> str | None:
    limit = cfg.hygiene.max_root_source_files
    if limit is None:
        return None
    allow = set(cfg.hygiene.root_source_allow)
    root_sources = sorted(
        path
        for path in files
        if "/" not in path
        and path not in allow
        and PurePosixPath(path).suffix.lower() in SOURCE_SUFFIXES
        and matches(path, cfg.source)
        and not matches(path, cfg.generated)
        and not matches(path, cfg.vendor)
    )
    if len(root_sources) <= limit:
        return None
    shown = ", ".join(root_sources)
    return (
        f"{len(root_sources)} source files at repo root (max {limit}): "
        f"{shown}; move project code into folders"
    )


def hygiene_check(
    root: Path, cfg: Config, *, state_root: Path | None = None
) -> HygieneResult:
    """Return the failed hygiene items and any skip note."""
    hygiene = cfg.hygiene
    failures = [
        f"missing {name}"
        for name in hygiene.require_files
        if not (root / name).exists()
        and not (state_root is not None and (state_root / name).exists())
    ]
    files: list[str] | None = None
    if hygiene.pytest_timeout or hygiene.max_root_source_files is not None:
        try:
            files = listed_files(root)
        except (OSError, subprocess.SubprocessError):
            files = []
    if hygiene.pytest_timeout and files is not None:
        message = pytest_timeout_failure(root, files)
        if message:
            failures.append(message)
    if files is not None:
        root_msg = _root_source_failure(files, cfg)
        if root_msg:
            failures.append(root_msg)
    note = None
    limit = hygiene.max_unpushed_commits
    if limit is not None:
        more, note = unpushed_problem(root, limit)
        failures += more
    return HygieneResult(failures, note)
