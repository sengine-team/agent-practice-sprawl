"""Measure copied blocks by running jscpd and mapping its JSON report."""

from __future__ import annotations

import json
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import relative_posix
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.readers.tool_result import ToolResult, failed, parse_text
from agent_practice_sprawl.readers.tools import run_tool

if TYPE_CHECKING:
    from collections.abc import Sequence

JSCPD_ENV: Final = "AGENT_PRACTICE_SPRAWL_JSCPD"
JSCPD_DEFAULT: Final = ("npx", "--yes", "jscpd@5.4.3")
JSCPD_TIMEOUT: Final = 15.0
MIN_TOKENS: Final = 50
REPORT_NAME: Final = "jscpd-report.json"
JSCPD_UNPARSEABLE: Final = "jscpd: unparseable output"


class ReportError(ValueError):
    """The jscpd report does not have the expected shape."""


PAIR_SEP: Final = " <> "
"""Joins the two paths of a pair identity (clones and co-change)."""


def pair_id(a: str, b: str) -> str:
    """Return the order-independent id of a pair of paths."""
    return PAIR_SEP.join(sorted((a, b)))


def _file_name(entry: object) -> str:
    if not is_object(entry):
        raise ReportError("file entry is not an object")
    name = entry.get("name")
    if not isinstance(name, str):
        raise ReportError("file entry has no name")
    return name


def _copied_lines(dup: dict[str, object]) -> int:
    """Return the clone's ``lines`` field, else the first file's end-start+1."""
    lines = dup.get("lines")
    if isinstance(lines, int) and not isinstance(lines, bool):
        return lines
    first = dup.get("firstFile")
    if not is_object(first):
        raise ReportError("clone has no line count")
    start, end = first.get("start"), first.get("end")
    if not isinstance(start, int) or not isinstance(end, int):
        raise ReportError("clone has no line range")
    return end - start + 1


def parse_jscpd_report(text: str, root: Path) -> dict[str, int]:
    """Map a jscpd JSON report to total copied lines per pair id.

    Raises ``ValueError`` (including ``json.JSONDecodeError``) when the text is
    not a report of the expected shape.
    """
    data: object = json.loads(text)
    if not is_object(data):
        raise ReportError("report is not an object")
    duplicates = data.get("duplicates")
    if not is_list(duplicates):
        raise ReportError("report has no duplicates list")
    totals: dict[str, int] = defaultdict(int)
    for dup in duplicates:
        if not is_object(dup):
            raise ReportError("clone is not an object")
        first = relative_posix(_file_name(dup.get("firstFile")), root)
        second = relative_posix(_file_name(dup.get("secondFile")), root)
        totals[pair_id(first, second)] += _copied_lines(dup)
    return dict(totals)


def run_jscpd(
    root: Path, paths: Sequence[str], min_lines: int
) -> dict[str, int] | ToolResult:
    """Run jscpd on ``paths`` (repo-relative) and return copied lines per pair.

    Paths are separate argv entries. ``--absolute`` is required because jscpd's
    relative names are relative to the common folder of its inputs, which
    loses the directory when two files share a basename. A failed run returns
    its ``ToolResult``.
    """
    if not paths:
        return {}
    with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-jscpd-") as tmp:
        result = run_tool(
            JSCPD_ENV,
            JSCPD_DEFAULT,
            [
                "--silent",
                "--absolute",
                "--reporters",
                "json",
                "--output",
                tmp,
                "--min-tokens",
                str(MIN_TOKENS),
                "--min-lines",
                str(min_lines),
                *paths,
            ],
            root,
            JSCPD_TIMEOUT,
        )
        if not result.ok:
            return result
        report = Path(tmp) / REPORT_NAME
        try:
            text = report.read_text(encoding="utf-8")
        except FileNotFoundError:
            return failed("jscpd: no report written")
        except (OSError, UnicodeDecodeError):
            return failed(JSCPD_UNPARSEABLE)
    return parse_text(
        text, lambda body: parse_jscpd_report(body, root.resolve()), JSCPD_UNPARSEABLE
    )
