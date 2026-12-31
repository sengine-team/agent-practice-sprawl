"""Run ast-grep over the repo."""

from __future__ import annotations

import os
import sys
import time
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.readers.capabilities import RULES_DIR
from agent_practice_sprawl.readers.matches import Match, parse_matches
from agent_practice_sprawl.readers.tool_result import ToolResult, parse_output
from agent_practice_sprawl.readers.tools import run_tool

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path

ASTGREP_ENV: Final = "AGENT_PRACTICE_SPRAWL_ASTGREP"
ASTGREP_DEFAULT: Final = ("uvx", "--from", "ast-grep-cli==0.51.3", "ast-grep")
ASTGREP_TIMEOUT: Final = 30.0
# Larger batches cut repeated uvx startup while keeping ast-grep's peak memory bounded.
BATCH_FILES: Final = 400
_WINDOWS_PATH_BYTES: Final = 12 * 1024
_OTHER_PATH_BYTES: Final = 96 * 1024
UNPARSEABLE: Final = "ast-grep: unparseable output"
SGCONFIG: Final = RULES_DIR / "sgconfig.yml"
TEST_SGCONFIG: Final = RULES_DIR / "test_scan" / "sgconfig.yml"

SURFACE_PREFIX: Final = "surface-"


def _path_batches(paths: Sequence[str]) -> Iterator[Sequence[str]]:
    """Yield paths bounded by item count and command argument size."""
    limit = _WINDOWS_PATH_BYTES if sys.platform == "win32" else _OTHER_PATH_BYTES
    batch: list[str] = []
    size = 0
    for path in paths:
        path_size = len(os.fsencode(path)) + 1
        if batch and (len(batch) == BATCH_FILES or size + path_size > limit):
            yield batch
            batch, size = [], 0
        batch.append(path)
        size += path_size
    if batch:
        yield batch


def run_astgrep(
    root: Path, paths: Sequence[str], config: Path, *, timeout: float = ASTGREP_TIMEOUT
) -> list[Match] | ToolResult:
    """Scan ``paths`` (repo-relative) with every rule ``config`` lists.

    ast-grep prints up to 100 times the size of the source, so this scans in
    batches and keeps only the parsed matches. ``timeout`` covers all batches.
    """
    matches: list[Match] = []
    deadline = time.monotonic() + timeout
    for batch in _path_batches(paths):
        args = ["scan", "-c", str(config), "--json=stream", "--", *batch]
        left = max(deadline - time.monotonic(), 0.001)
        result = run_tool(ASTGREP_ENV, ASTGREP_DEFAULT, args, root, left)
        found = parse_output(
            result, lambda text: parse_matches(text, root.resolve()), UNPARSEABLE
        )
        if isinstance(found, ToolResult):
            return found
        matches += found
    return matches
