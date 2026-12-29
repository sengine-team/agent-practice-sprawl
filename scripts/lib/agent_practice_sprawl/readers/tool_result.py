"""What a tool run gave back, and how a failure reads."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Callable

MAX_ERROR_CHARS: Final = 200


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    stdout: str
    error: str
    returncode: int = 0
    stderr: str = ""


def _one_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:MAX_ERROR_CHARS]
    return ""


def failed(error: str) -> ToolResult:
    return ToolResult(ok=False, stdout="", error=error)


def failure(message: str) -> ToolResult:
    return failed(_one_line(message))


def no_report(done: ToolResult, tool: str) -> ToolResult:
    """The failure of a tool that ran but left no report: its last line."""
    lines = [line.strip() for line in done.stdout.splitlines() if line.strip()]
    return failed(f"{tool}: {lines[-1] if lines else 'no report'}"[:MAX_ERROR_CHARS])


def failed_tool(
    message: str,
    *,
    stdout: str,
    stderr: str | None,
    returncode: int,
    keep_output: bool,
) -> ToolResult:
    if not keep_output:
        return failure(message)
    return ToolResult(
        ok=False,
        stdout=stdout,
        error=_one_line(message),
        returncode=returncode,
        stderr=stderr or "",
    )


def parse_text[T](
    text: str,
    parse: Callable[[str], T],
    unparseable: str,
    errors: tuple[type[Exception], ...] = (ValueError,),
) -> T | ToolResult:
    try:
        return parse(text)
    except errors:
        return failed(unparseable)


def parse_output[T](
    result: ToolResult,
    parse: Callable[[str], T],
    unparseable: str,
    errors: tuple[type[Exception], ...] = (ValueError,),
) -> T | ToolResult:
    if not result.ok:
        return result
    return parse_text(result.stdout, parse, unparseable, errors)
