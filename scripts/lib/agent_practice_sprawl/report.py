"""Render findings as text for people or JSON for tools."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from typing import TYPE_CHECKING

from agent_practice_sprawl.arch_history import HISTORY_NOTE_KEY
from agent_practice_sprawl.diffsize import DIFF_NOTE_KEY
from agent_practice_sprawl.exceptions import NOTES as EXCEPTION_NOTES
from agent_practice_sprawl.graph import GRAPH_NOTES
from agent_practice_sprawl.jsonshape import is_list
from agent_practice_sprawl.measure import LEFT_OUT_NOTES, measurement_to_json
from agent_practice_sprawl.moves import MOVES_NOTES
from agent_practice_sprawl.planlint import PLAN_NOTE_KEY
from agent_practice_sprawl.repo_checks import HYGIENE_NOTE_KEY
from agent_practice_sprawl.scope_measure import COCHANGE_NOTE_KEY
from agent_practice_sprawl.smells import smell_of
from agent_practice_sprawl.smells_python import UNPARSED_NOTES
from agent_practice_sprawl.toolgates import API_NOTE_KEY

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agent_practice_sprawl.compare import Finding
    from agent_practice_sprawl.config import Mode
    from agent_practice_sprawl.records import Measurement


def info_notes(m: Measurement) -> list[str]:
    """Return the measurement's info notes, such as a skipped co-change."""
    note = m.extra.get(COCHANGE_NOTE_KEY)
    notes = [note] if isinstance(note, str) else []
    history = m.extra.get(HISTORY_NOTE_KEY)
    if isinstance(history, str):
        notes.append(history)
    diff = m.extra.get(DIFF_NOTE_KEY)
    if isinstance(diff, str):
        notes.append(diff)
    plan = m.extra.get(PLAN_NOTE_KEY)
    if isinstance(plan, str):
        notes.append(plan)
    api = m.extra.get(API_NOTE_KEY)
    if isinstance(api, str):
        notes.append(api)
    hygiene = m.extra.get(HYGIENE_NOTE_KEY)
    if isinstance(hygiene, str):
        notes.append(hygiene)
    graph = m.extra.get(GRAPH_NOTES)
    if is_list(graph):
        notes += [item for item in graph if isinstance(item, str)]
    for key in (LEFT_OUT_NOTES, MOVES_NOTES, EXCEPTION_NOTES, UNPARSED_NOTES):
        listed = m.extra.get(key)
        if is_list(listed):
            notes += [item for item in listed if isinstance(item, str)]
    return notes


def with_fixes(findings: Sequence[Finding], fixes: Mapping[str, str]) -> list[Finding]:
    """Append the catalogue's fix sentence to each smell finding's detail.

    ``fixes`` maps a smell id to its fix. A smell finding's kind is its
    section, ``smell-<id>`` or ``smell-<id>-full``. Other findings, including
    the ``baseline`` warns that seed a smell section, are returned unchanged.
    The fix goes into the detail, so the JSON output and the Stop hook show it.
    """
    result: list[Finding] = []
    for finding in findings:
        smell_id = smell_of(finding.kind)
        fix = None if smell_id is None else fixes.get(smell_id)
        if fix is None:
            result.append(finding)
        else:
            result.append(replace(finding, detail=f"{finding.detail}. Fix: {fix}"))
    return result


def render_text(findings: list[Finding], mode: Mode, notes: Sequence[str] = ()) -> str:
    """One line per finding, one ``INFO`` line per note, then ``N fail, M warn``."""
    lines = [
        f"{f.severity.upper()} {f.kind} {f.identity}: {f.detail}" for f in findings
    ]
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
