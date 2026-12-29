"""Turn the output of a native tool into findings."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.rulegen.charter import ASK_OVERSEER, guidance
from agent_practice_sprawl.rulegen.python import last_words, only_unmatched

if TYPE_CHECKING:
    from collections.abc import Callable

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.tool_result import ToolResult
HINT: Final = f"import from an allowed module or a public file, or {ASK_OVERSEER}"


def judge(
    cfg: Config,
    tool: tuple[str, str],
    result: ToolResult,
    pick: Callable[[str], bool],
    where: Callable[[str], str | None] = lambda _line: None,
) -> list[Finding]:
    """Findings from one ``(language, label)`` run; ``where`` names a line's module."""
    lang, label = tool
    if not result.ok:
        return [Finding("tool-unavailable", lang, f"{label}: {result.error}", "warn")]
    if result.returncode == 0:
        return []
    lines = [_clean(line) for line in result.stdout.splitlines() if pick(line)]
    if not lines:
        if only_unmatched(result.stdout):  # the edge check judges stale exceptions
            return []
        error = result.error or last_words(result.stdout, f"exit {result.returncode}")
        return [Finding("tool-unavailable", lang, f"{label}: {error}", "warn")]
    names = {m.name: m for m in cfg.modules}
    severity = cfg.section_severity.get("boundary", "fail")
    return [
        Finding(
            "boundary", f"{label}: {line}", f"{label} reports {line}; {fix}", severity
        )
        for line in dict.fromkeys(lines)
        for module in (names.get(where(line) or ""),)
        for fix in (guidance(module) if module else HINT,)
    ]


def _clean(line: str) -> str:
    return line.strip().removeprefix("-").strip()
