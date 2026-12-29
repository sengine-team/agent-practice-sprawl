"""Read a plan's status and approval lines."""

from __future__ import annotations

import re
from typing import Final

from agent_practice_sprawl.plans.budget import APPROVAL_LINE
from agent_practice_sprawl.plans.markdown import raw_sections, unfenced
from agent_practice_sprawl.plans.modules import MODULE_BUDGETS_HEADING

TERMINAL_STATUSES: Final = frozenset(
    {"implemented", "superseded", "retired", "abandoned"}
)
METADATA_ENTRY: Final = re.compile(
    r"([A-Za-z_](?:[A-Za-z0-9_ -]{0,60}[A-Za-z0-9_-])?): +"
    r"([A-Za-z0-9_](?:[^:#\x00-\x1f\x7f-\x9f\u2028\u2029\ufffe\uffff]|:(?! |$)|(?<! )#)*)"
)
METADATA_COMMENT_OR_BLANK: Final = re.compile(
    r"[ \t]*(?:#[^\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ufffe\uffff]*)?"
)
IMPACT_SECTIONS: Final = ("Units", MODULE_BUDGETS_HEADING)


def _terminal_status(text: str) -> str | None:
    """Read a terminal status only from a leading mapping of plain one-line values.

    Agent Practice Docs writes ``Status:`` and ``Last verified:``, so keys ignore case.
    """
    opener, _, rest = text.replace("\r\n", "\n").partition("\n")
    if opener != "---":
        return None
    lines = rest.split("\n")
    entries: dict[str, str] = {}
    for index, line in enumerate(lines):
        if line == "---":
            following = next((line for line in lines[index + 1 :] if line.strip()), "")
            status = entries.get("status")
            return (
                status if following != "---" and status in TERMINAL_STATUSES else None
            )
        if METADATA_COMMENT_OR_BLANK.fullmatch(line):
            continue
        match = METADATA_ENTRY.fullmatch(line)
        if match is None or match[1].lower() in entries:
            return None
        entries[match[1].lower()] = match[2].rstrip(" ")
    return None


def skip_status(text: str, base: bytes | None) -> str | None:
    status = _terminal_status(text)
    if status is None or not base:
        return None
    try:
        old = base.decode("utf-8")
    except UnicodeDecodeError:
        return None
    current = raw_sections(text, IMPACT_SECTIONS)
    return (
        status
        if current is not None and current == raw_sections(old, IMPACT_SECTIONS)
        else None
    )


def approval_lines(text: str) -> set[str]:
    return {line.strip() for _, line in unfenced(text) if APPROVAL_LINE.match(line)}
