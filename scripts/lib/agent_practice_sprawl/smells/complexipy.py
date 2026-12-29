"""Functions that are hard to follow, from complexipy."""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.readers.tools import run_tool
from agent_practice_sprawl.smells.common import Tally, batches, is_int
from agent_practice_sprawl.smells.python_output import OutputError, UnparsedFiles
from agent_practice_sprawl.smells.ruff import TOOL_TIMEOUT

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from agent_practice_sprawl.smells.entries import Smell
COMPLEXIPY_ENV: Final = "AGENT_PRACTICE_SPRAWL_COMPLEXIPY"
COMPLEXIPY_DEFAULT: Final = ("uvx", "complexipy==9.0.0")
COMPLEXIPY = "complexipy"
COGNITIVE_RULE: Final = "cognitive-complexity"
_COMPLEXIPY_FAIL: Final = re.compile(
    r"Failed to process (?P<path>.+?) - Please check file/folder exists"
    r" or check syntax"
)


def _complexity_rows(text: str) -> list[tuple[str, int, int]]:
    """Return ``(path, first line, cognitive complexity)`` per function."""
    data: object = json.loads(text)
    if not is_list(data):
        raise OutputError("complexipy report is not a list")
    rows: list[tuple[str, int, int]] = []
    for item in data:
        if not is_object(item):
            raise OutputError("complexipy entry is not an object")
        path, line, score = (
            item.get("path"),
            item.get("line_start"),
            item.get("complexity"),
        )
        if not isinstance(path, str) or not is_int(line) or not is_int(score):
            raise OutputError("complexipy entry has no path, line or score")
        rows.append((path, line, score))
    return rows


def _complexipy_failed(text: str, files: Collection[str]) -> set[str]:
    """Paths in ``files`` that complexipy said it could not process."""
    known = set(files)
    found: set[str] = set()
    for match in _COMPLEXIPY_FAIL.finditer(text):
        raw = PurePosixPath(match.group("path").strip()).as_posix().removeprefix("./")
        if raw in known:
            found.add(raw)
            continue
        for name in known:
            if raw.endswith("/" + name):
                found.add(name)
                break
    return found


def _tally_complexity(
    rows: Sequence[tuple[str, int, int]],
    smell: Smell,
    tally: Tally,
    skipped: Collection[str],
) -> None:
    """Count functions over the threshold, except files in ``skipped``."""
    if smell.threshold is None:
        return
    for path, line, score in rows:
        posix = PurePosixPath(path).as_posix()
        if posix in skipped or score <= smell.threshold:
            continue
        tally.add(smell.id, posix, line)


def _report_text(report: Path) -> str | ToolResult | None:
    """Read a complexipy report. ``None`` means the file was not written."""
    try:
        return report.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError):
        return failed("complexipy: unparseable output")


def _parsed_rows(text: str) -> list[tuple[str, int, int]] | ToolResult:
    try:
        return _complexity_rows(text)
    except ValueError:
        return failed("complexipy: unparseable output")


def _named_complexipy_failures(
    result: ToolResult,
    text: str | None,
    batch: Sequence[str],
) -> tuple[set[str], list[tuple[str, int, int]]] | ToolResult:
    """Files complexipy refused, plus the report rows of the files it read.

    A run that names no file in the batch, or that writes no readable report,
    returns the tool failure.
    """
    broken = _complexipy_failed(f"{result.stdout}\n{result.stderr}", set(batch))
    if not broken or text is None:
        return result
    rows = _parsed_rows(text)
    if isinstance(rows, ToolResult):
        return rows
    return broken, rows


def _scan_complexipy_batch(
    root: Path,
    batch: Sequence[str],
    smell: Smell,
    tally: Tally,
    unparsed: UnparsedFiles,
) -> ToolResult | None:
    with tempfile.TemporaryDirectory(prefix="sprawl-complexipy-") as tmp:
        report = Path(tmp) / "report.json"
        result = run_tool(
            COMPLEXIPY_ENV,
            COMPLEXIPY_DEFAULT,
            [
                "--isolated",
                "--no-ignore",
                "--ignore-complexity",
                "--quiet",
                "--color",
                "no",
                "--output-format",
                "json",
                "--cache-dir",
                str(Path(tmp) / "cache"),
                "--output",
                str(report),
                *batch,
            ],
            root,
            TOOL_TIMEOUT,
            keep_output=True,
        )
        text = _report_text(report)
        if isinstance(text, ToolResult):
            return text
        if not result.ok:
            counted = _named_complexipy_failures(result, text, batch)
            if isinstance(counted, ToolResult):
                return counted
            broken, parsed = counted
            unparsed.add(COMPLEXIPY, broken)
            _tally_complexity(parsed, smell, tally, broken)
            return None
        if text is None:
            return failed("complexipy: no report written")
        rows = _parsed_rows(text)
        if isinstance(rows, ToolResult):
            return rows
        _tally_complexity(rows, smell, tally, ())
    return None


def scan_complexipy(
    root: Path,
    files: Sequence[str],
    smell: Smell | None,
    tally: Tally,
    unparsed: UnparsedFiles,
) -> ToolResult | None:
    """Count each function whose cognitive complexity is above the threshold.

    The identity's count is 1 per function over the limit, whatever its score.
    A file complexipy cannot process is left out and recorded on ``unparsed``.
    The report's other files still count. A run that fails without naming a
    file, or that writes no report, still fails the source.
    """
    if smell is None or smell.threshold is None or not files:
        return None
    for batch in batches(files):
        failure = _scan_complexipy_batch(root, batch, smell, tally, unparsed)
        if failure is not None:
            return failure
    return None


def cognitive_smell(
    cat: dict[str, Smell], index: Mapping[tuple[str, str], str]
) -> Smell | None:
    """The cognitive-complexity smell, or ``None`` when absent or ``off``."""
    smell_id = index.get((COMPLEXIPY, COGNITIVE_RULE))
    smell = cat[smell_id] if smell_id is not None else None
    if smell is not None and smell.severity == "off":
        return None
    return smell
