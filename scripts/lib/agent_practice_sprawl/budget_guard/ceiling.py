"""A soft 2,500-line target (warn) and a 4,000-line ceiling (fail) per module.

A valid ``ceiling_signoff = { date, reason, expires }`` in agent-practice-sprawl.toml lifts the ceiling.
"""

from __future__ import annotations

import re
import tomllib
from contextlib import suppress
from datetime import date, datetime
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.lines import UNASSIGNED
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.planmarkdown import words

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from agent_practice_sprawl.config import Config

CEILING_LINES: Final = 4000
SOFT_TARGET_LINES: Final = 2500
MIN_REASON_WORDS: Final = 5
SIGNOFF_KEY: Final = "ceiling_signoff"
ISO_DATE: Final = re.compile(r"\d{4}-\d{2}-\d{2}")


type Problems = tuple[str, ...]  # what is wrong with a sign-off; () when good


def _signoffs(root: Path, today: date) -> dict[str, Problems]:
    """Return each module's sign-off, judged. An unreadable config gives none."""
    try:
        data = tomllib.loads((root / CONFIG).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    found: dict[str, Problems] = {}
    for table in tables(data.get("module")):
        if isinstance(name := table.get("name"), str) and SIGNOFF_KEY in table:
            found[name] = _judge(table[SIGNOFF_KEY], today)
    return found


def tables(value: object) -> list[dict[str, object]]:
    return [item for item in value if is_object(item)] if is_list(value) else []


def _judge(value: object, today: date) -> Problems:
    if not is_object(value):
        return ("it is not a table with a date and a reason",)
    problems: list[str] = []
    if _as_date(value.get("date")) is None:
        problems.append("its date is missing or not YYYY-MM-DD")
    reason = value.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        problems.append("its reason is missing")
    elif words(reason) < MIN_REASON_WORDS:
        problems.append(f"its reason has under {MIN_REASON_WORDS} words")
    if (expires := _as_date(value.get("expires", today))) is None:
        problems.append("its expires is not YYYY-MM-DD")
    elif today > expires:
        problems.append(f"sign-off expired on {expires}")
    return tuple(problems)


def _as_date(value: object) -> date | None:
    """A TOML date, or a ``YYYY-MM-DD`` string, as a date; else None."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and ISO_DATE.fullmatch(value):
        with suppress(ValueError):
            return date.fromisoformat(value)
    return None


def ceiling_findings(
    root: Path, cfg: Config, source_lines: Mapping[str, int], today: date
) -> list[Finding]:
    """Fail each module over the ceiling that has no valid sign-off.

    A module over the soft target but within the ceiling only warns.
    """
    known = {module.name for module in cfg.modules}
    over = {
        name: lines
        for name, lines in source_lines.items()
        if lines > SOFT_TARGET_LINES and name != UNASSIGNED and name in known
    }
    if not over:
        return []
    signoffs = _signoffs(root, today)
    findings: list[Finding] = []
    for name, lines in sorted(over.items()):
        if (signoff := signoffs.get(name)) == ():
            continue
        if lines <= CEILING_LINES:
            detail = f"{lines} source lines, over the {SOFT_TARGET_LINES} soft target; consider splitting it"
            findings.append(Finding("module-ceiling", name, detail, "warn"))
            continue
        head = f"{lines} source lines, over the {CEILING_LINES} ceiling"
        if signoff is None:
            tail = f"; split it, or get the accountable overseer's sign-off with {SIGNOFF_KEY} in agent-practice-sprawl.toml"
        else:
            tail = f"; its {SIGNOFF_KEY} does not count: {'; '.join(signoff)}"
        findings.append(Finding("module-ceiling", name, head + tail, "fail"))
    return findings
