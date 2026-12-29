"""Docstrings that disagree with their signature, from pydoclint."""

from __future__ import annotations

import re
import tempfile
import tomllib
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.readers.tools import run_tool
from agent_practice_sprawl.smells.common import Tally, batches
from agent_practice_sprawl.smells.ruff import TOOL_TIMEOUT

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.smells.python_output import UnparsedFiles
PYDOCLINT_ENV: Final = "AGENT_PRACTICE_SPRAWL_PYDOCLINT"
PYDOCLINT_DEFAULT: Final = ("uvx", "pydoclint==0.12.0")
"""pydoclint parses with the interpreter that runs it, so it runs under the
repo's minimum Python (``pydoclint_command``). ruff and complexipy have their
own parsers: ruff with ``--isolated`` and no ``--target-version`` accepts the
newest syntax, and complexipy does too, so they get no version (Ruling 1b-Y)."""
_MINIMUM: Final = re.compile(r"^\s*(?:>=|~=|==)\s*(3\.\d+)")
PYDOCLINT = "pydoclint"
PYDOCLINT_SYNTAX_CODE: Final = "DOC002"
_PYDOCLINT_LINE: Final = re.compile(r"^(?P<path>.+?):(?P<line>\d+): (?P<code>DOC\d+):")


def requires_python(root: Path) -> str | None:
    """Return the ``X.Y`` minimum of ``[project] requires-python``, or ``None``.

    The minimum is the first ``>=``, ``~=`` or ``==`` clause, such as ``3.14``
    from ``>=3.14``. A missing or unreadable ``pyproject.toml``, no such key,
    or no such clause gives ``None``.
    """
    try:
        text = (root / "pyproject.toml").read_text(encoding="utf-8")
        data: dict[str, object] = tomllib.loads(text)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    project = data.get("project")
    spec = project.get("requires-python") if is_object(project) else None
    if not isinstance(spec, str):
        return None
    for clause in spec.split(","):
        found = _MINIMUM.match(clause)
        if found is not None:
            return found.group(1)
    return None


def pydoclint_command(root: Path) -> tuple[str, ...]:
    """The default pydoclint command, run by uv under the repo's minimum Python.

    Without one, uv picks its default interpreter. ``AGENT_PRACTICE_SPRAWL_PYDOCLINT``
    still replaces the whole command.
    """
    version = requires_python(root)
    if version is None:
        return PYDOCLINT_DEFAULT
    return (PYDOCLINT_DEFAULT[0], "--python", version, *PYDOCLINT_DEFAULT[1:])


def _tally_pydoclint(
    result: ToolResult,
    rules: dict[str, str],
    tally: Tally,
    unparsed: UnparsedFiles,
) -> ToolResult | None:
    """Count one pydoclint run's violations, or return why they cannot be read.

    A ``DOC002`` line leaves that file out and records it on ``unparsed``.
    A run that exits non-zero with no violation lines is still a tool failure.
    """
    matches = [
        match
        for text in result.stdout.splitlines()
        if (match := _PYDOCLINT_LINE.match(text)) is not None
    ]
    if result.returncode != 0 and not matches:
        last = next(
            (t.strip() for t in reversed(result.stdout.splitlines()) if t.strip()),
            "",
        )
        return failed(f"pydoclint: no report in its output: {last[:100]}")
    broken = {
        PurePosixPath(match["path"]).as_posix()
        for match in matches
        if match["code"] == PYDOCLINT_SYNTAX_CODE
    }
    unparsed.add(PYDOCLINT, broken)
    for match in matches:
        path = PurePosixPath(match["path"]).as_posix()
        if path in broken:
            continue
        smell_id = rules.get(match["code"])
        if smell_id is not None:
            tally.add(smell_id, path, int(match["line"]))
    return None


def scan_pydoclint(
    root: Path,
    files: Sequence[str],
    rules: dict[str, str],
    tally: Tally,
    unparsed: UnparsedFiles,
) -> ToolResult | None:
    if not rules or not files:
        return None
    with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-pydoclint-") as tmp:
        config = Path(tmp) / "empty.toml"
        config.write_text("[tool.pydoclint]\n", encoding="utf-8")
        config.chmod(0o644)
        for batch in batches(files):
            result = run_tool(
                PYDOCLINT_ENV,
                pydoclint_command(root),
                [
                    "--config",
                    str(config),
                    "--style=google",
                    "--check-return-types=False",
                    "--quiet",
                    "--show-filenames-in-every-violation-message=True",
                    *batch,
                ],
                root,
                TOOL_TIMEOUT,
                ok_codes=(0, 1),
                stderr_to_stdout=True,
            )
            if not result.ok:
                return result
            failure = _tally_pydoclint(result, rules, tally, unparsed)
            if failure is not None:
                return failure
    return None
