"""Turn what sources report outside the ratcheted sections into findings."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.checks.model import UNPACKAGED_PYTHON
from agent_practice_sprawl.contracts.check import CONTRACT_DRIFT, CONTRACT_NO_BASE_KEY
from agent_practice_sprawl.decisions.trace import ADR_EDITS, EDIT_KIND
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.inspect.apibreaks import API_BREAK, API_NO_BASE_KEY
from agent_practice_sprawl.jsonshape import is_object, strings
from agent_practice_sprawl.reuse import license_rows
from agent_practice_sprawl.scope import LINKED_PREFIX_KEY
from agent_practice_sprawl.shscan import UNRESOLVED_KEY

if TYPE_CHECKING:
    from agent_practice_sprawl.records import Measurement
MAX_LISTED_PATHS: Final = 5


def _listed(paths: list[str]) -> str:
    shown = ", ".join(paths[:MAX_LISTED_PATHS])
    more = len(paths) - MAX_LISTED_PATHS
    return f"{shown} and {more} more" if more > 0 else shown


def _shell_gaps(m: Measurement) -> list[Finding]:
    shell = m.extra.get(UNRESOLVED_KEY)
    return [
        Finding("graph-coverage", ident, str(detail), "warn")
        for ident, detail in (shell if is_object(shell) else {}).items()
    ]


def _uncompared(m: Measurement) -> list[Finding]:
    """A gate that found no base to compare with. No baseline can accept it away."""
    gates = ((API_BREAK, API_NO_BASE_KEY), (CONTRACT_DRIFT, CONTRACT_NO_BASE_KEY))
    return [
        Finding(section, "base", detail, "fail")
        for section, key in gates
        if isinstance(detail := m.extra.get(key), str)
    ]


def extra_findings(m: Measurement) -> list[Finding]:
    findings: list[Finding] = []
    rejected = m.extra.get("rejected")
    for name, paths in (rejected if is_object(rejected) else {}).items():
        findings.append(
            Finding("rejected", name, f"present: {_listed(strings(paths))}", "fail")
        )
    boundaries = m.extra.get("boundaries")
    for name, status in (boundaries if is_object(boundaries) else {}).items():
        if status != "pass":
            detail = "command failed" if status == "fail" else str(status)
            findings.append(Finding("boundary", name, detail, "fail"))
    findings.extend(
        Finding("hygiene", item, "hygiene item failed", "fail")
        for item in strings(m.extra.get("hygiene"))
    )
    findings.extend(Finding("license", *row) for row in license_rows(m.extra))
    findings.extend(_uncompared(m))
    edits = m.extra.get(ADR_EDITS)
    findings.extend(
        Finding(EDIT_KIND, ident, str(detail), "warn")
        for ident, detail in (edits if is_object(edits) else {}).items()
    )
    unpackaged = m.extra.get(UNPACKAGED_PYTHON)
    if isinstance(unpackaged, int) and unpackaged > 0:
        detail = (
            f"{unpackaged} Python files not in any package; "
            "imports between them are not checked"
        )
        findings.append(Finding("graph-coverage", "python", detail, "warn"))
    findings.extend(_shell_gaps(m))
    findings.extend(
        Finding(
            "linked-prefix-group",
            ident,
            "file-name prefix group with imports between groups",
            "warn",
        )
        for ident in strings(m.extra.get(LINKED_PREFIX_KEY))
    )
    return findings
