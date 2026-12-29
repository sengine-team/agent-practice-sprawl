"""Smells ruff finds."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import relative_posix
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.readers.tools import run_tool
from agent_practice_sprawl.smells.common import Tally, batches, is_int
from agent_practice_sprawl.smells.handlers import reporting_handlers
from agent_practice_sprawl.smells.python_output import OutputError, UnparsedFiles

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

RUFF_ENV: Final = "AGENT_PRACTICE_SPRAWL_RUFF"
RUFF_DEFAULT: Final = ("uvx", "ruff@0.17.6")
TOOL_TIMEOUT: Final = 15.0
RUFF = "ruff"
RUFF_SYNTAX_CODE: Final = "invalid-syntax"
BROAD_EXCEPT: Final = "BLE001"


def _ruff_findings(text: str, root: Path) -> list[tuple[str, int, str]]:
    """Return ``(path, line, code)`` for each ruff finding, syntax errors included."""
    data: object = json.loads(text)
    if not is_list(data):
        raise OutputError("ruff report is not a list")
    found: list[tuple[str, int, str]] = []
    for item in data:
        if not is_object(item):
            raise OutputError("ruff finding is not an object")
        code, name = item.get("code"), item.get("filename")
        location = item.get("location")
        row = location.get("row") if is_object(location) else None
        if code is None:
            code = RUFF_SYNTAX_CODE
        if not isinstance(code, str) or not isinstance(name, str) or not is_int(row):
            raise OutputError("ruff finding has no code, file or row")
        found.append((relative_posix(name, root), row, code))
    return found


def smell_for_code(rules: Mapping[str, str], code: str) -> str | None:
    """The smell of a reported ruff ``code``: an exact entry, else the longest prefix.

    A smell defined by a prefix such as ``PERF`` owns every code that starts
    with it, such as ``PERF401``.
    """
    for length in range(len(code), 0, -1):
        smell_id = rules.get(code[:length])
        if smell_id is not None:
            return smell_id
    return None


def _without_reported(
    root: Path, findings: list[tuple[str, int, str]]
) -> list[tuple[str, int, str]]:
    """Drop each broad ``except`` that logs, returns or stores its error."""
    paths = {path for path, _, code in findings if code == BROAD_EXCEPT}
    reported = {path: reporting_handlers(root / path) for path in paths}
    return [
        (path, line, code)
        for path, line, code in findings
        if code != BROAD_EXCEPT or line not in reported[path]
    ]


def scan_ruff(
    root: Path,
    files: Sequence[str],
    rules: dict[str, str],
    tally: Tally,
    unparsed: UnparsedFiles,
) -> ToolResult | None:
    """Run ruff on ``files``; return its failed ``ToolResult``, else ``None``.

    A file ruff reports as ``invalid-syntax`` is left out of the counts and
    recorded on ``unparsed``. Other files in the same run still count.
    """
    if not rules or not files:
        return None
    resolved = root.resolve()
    for batch in batches(files):
        result = run_tool(
            RUFF_ENV,
            RUFF_DEFAULT,
            [
                "check",
                "--isolated",
                "--no-cache",
                "--ignore-noqa",
                "--select",
                ",".join(sorted(rules)),
                "--output-format",
                "json",
                *batch,
            ],
            root,
            TOOL_TIMEOUT,
            ok_codes=(0, 1),
        )
        if not result.ok:
            return result
        try:
            findings = _ruff_findings(result.stdout, resolved)
        except ValueError:
            return failed("ruff: unparseable output")
        broken = {path for path, _, code in findings if code == RUFF_SYNTAX_CODE}
        unparsed.add(RUFF, broken)
        for path, line, code in _without_reported(root, findings):
            if path in broken:
                continue
            smell_id = smell_for_code(rules, code)
            if smell_id is not None:
                tally.add(smell_id, path, line)
    return None
