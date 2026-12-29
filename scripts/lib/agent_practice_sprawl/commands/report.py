"""Render findings as text for people or JSON for tools."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from typing import TYPE_CHECKING

from agent_practice_sprawl.checks.exceptions import EXCEPTION_NOTES
from agent_practice_sprawl.checks.measurement import (
    LEFT_OUT_NOTES,
    measurement_to_json,
)
from agent_practice_sprawl.checks.repo_checks import HYGIENE_NOTE_KEY
from agent_practice_sprawl.checks.unparsed import UNPARSED_NOTES
from agent_practice_sprawl.commands.findings_text import format_findings
from agent_practice_sprawl.contracts.check import CONTRACT_NOTE_KEY
from agent_practice_sprawl.cycles import CYCLE_NOTES
from agent_practice_sprawl.decisions.trace import ADR_NOTE_KEY
from agent_practice_sprawl.diffsize.budget import DIFF_NOTE_KEY
from agent_practice_sprawl.guardrails import GUARDRAIL_NOTES
from agent_practice_sprawl.inspect.apibreaks import API_NOTE_KEY
from agent_practice_sprawl.inspect.arch_history import HISTORY_NOTE_KEY
from agent_practice_sprawl.jsonshape import is_list
from agent_practice_sprawl.modshape.fan import MODSHAPE_NOTES
from agent_practice_sprawl.plans import PLAN_NOTE_KEY
from agent_practice_sprawl.ratchet.moves import MOVES_NOTES
from agent_practice_sprawl.readers.graph import GRAPH_NOTES
from agent_practice_sprawl.scope import COCHANGE_NOTE_KEY
from agent_practice_sprawl.smells import smell_of
from agent_practice_sprawl.writes.check import WRITE_NOTES

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agent_practice_sprawl.config import Mode
    from agent_practice_sprawl.findings import Finding
    from agent_practice_sprawl.records import Measurement


def info_notes(m: Measurement) -> list[str]:
    """Return the measurement's info notes, such as a skipped co-change."""
    single_keys = (
        COCHANGE_NOTE_KEY,
        HISTORY_NOTE_KEY,
        DIFF_NOTE_KEY,
        PLAN_NOTE_KEY,
        API_NOTE_KEY,
        CONTRACT_NOTE_KEY,
        HYGIENE_NOTE_KEY,
        ADR_NOTE_KEY,
    )
    notes = [v for key in single_keys if isinstance(v := m.extra.get(key), str)]
    list_keys = (
        GRAPH_NOTES,
        LEFT_OUT_NOTES,
        MOVES_NOTES,
        EXCEPTION_NOTES,
        UNPARSED_NOTES,
        GUARDRAIL_NOTES,
        CYCLE_NOTES,
        MODSHAPE_NOTES,
        WRITE_NOTES,
    )
    for key in list_keys:
        listed = m.extra.get(key)
        if is_list(listed):
            notes += [item for item in listed if isinstance(item, str)]
    return notes


def with_fixes(findings: Sequence[Finding], fixes: Mapping[str, str]) -> list[Finding]:
    """Append each smell finding's catalogue fix sentence to its detail."""
    result: list[Finding] = []
    for finding in findings:
        smell_id = smell_of(finding.kind)
        fix = None if smell_id is None else fixes.get(smell_id)
        result.append(
            finding
            if fix is None
            else replace(finding, detail=f"{finding.detail}. Fix: {fix}")
        )
    return result


def render_text(
    findings: list[Finding],
    mode: Mode,
    notes: Sequence[str] = (),
    *,
    all_warnings: bool = False,
) -> str:
    """Render FAILs in full, WARN lines summarized unless ``all_warnings``, ``INFO`` notes, and totals."""
    lines = format_findings(findings, all_warnings=all_warnings)
    lines += [f"INFO {note}" for note in notes]
    fails = sum(1 for f in findings if f.severity == "fail")
    warns = len(findings) - fails
    if mode == "observe":
        tail = "(observe: not blocking)"
    else:
        tail = "(enforce: blocking)" if fails else "(enforce)"
    lines.append(f"{fails} fail, {warns} warn {tail}")
    return "\n".join(lines)


def render_json(findings: list[Finding], m: Measurement) -> str:
    """Return ``{"findings": [...], "measurement": {...}}`` as indented JSON."""
    data = {
        "findings": [asdict(f) for f in findings],
        "measurement": measurement_to_json(m),
    }
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False)


def render_runtimes(m: Measurement) -> str:
    """One ``source NAME: S s (STATUS)`` line per source, sorted by name."""
    lines: list[str] = []
    for name in sorted(m.runtimes):
        error = m.unavailable.get(name)
        if error is None:
            status = "ok"
        elif error == "timeout":
            status = "timeout"
        else:
            status = f"unavailable: {error}"
        lines.append(f"source {name}: {m.runtimes[name]:.2f} s ({status})")
    return "\n".join(lines)
