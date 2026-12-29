"""Read the findings of a check, and write the text the agent sees."""

from __future__ import annotations

import json
import shlex
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.commands.report import render_text
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.root import SHIM

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Severity
    from agent_practice_sprawl.hook.running import CheckRun
MAX_SUMMARY_CHANGES: Final = 10
EXIT_OK: Final = 0
EXIT_REGRESSION: Final = 1


def _severity(value: object) -> Severity | None:
    if value == "fail":
        return "fail"
    if value == "warn":
        return "warn"
    return None


def parsed_findings(ran: CheckRun) -> list[Finding] | str:
    """Parse the check's JSON stdout, or return what was wrong with it."""
    if ran.returncode not in (EXIT_OK, EXIT_REGRESSION):
        lines = ran.stderr.strip().splitlines()
        last = lines[-1] if lines else "no error output"
        return f"exit {ran.returncode}: {last}"
    try:
        data: object = json.loads(ran.stdout)
    except ValueError:
        return "output was not JSON"
    raw = data.get("findings") if is_object(data) else None
    if not is_list(raw):
        return "output had no findings list"
    found: list[Finding] = []
    for item in raw:
        if not is_object(item):
            return "a finding was not an object"
        kind, ident, detail = (item.get(k) for k in ("kind", "identity", "detail"))
        severity = _severity(item.get("severity"))
        if not (
            isinstance(kind, str) and isinstance(ident, str) and isinstance(detail, str)
        ) or (severity is None):
            return "a finding had a bad shape"
        found.append(Finding(kind, ident, detail, severity))
    return found


def severity_counts(findings: Sequence[Finding]) -> dict[str, int]:
    fails = sum(1 for f in findings if f.severity == "fail")
    return {"fail": fails, "warn": len(findings) - fails}


def _approval_lines(findings: Sequence[Finding]) -> list[str]:
    """One line per ``plan-approval`` warning, capped at ``MAX_SUMMARY_CHANGES``."""
    approvals = [f for f in findings if f.kind == "plan-approval"]
    lines = [f"plan-approval {f.identity}: {f.detail}" for f in approvals]
    lines = lines[:MAX_SUMMARY_CHANGES]
    more = len(approvals) - MAX_SUMMARY_CHANGES
    if more > 0:
        lines.append(f"and {more} more plan-approval warnings")
    return lines


def summary_text(findings: Sequence[Finding], log: Path) -> str:
    """Counts, the first ``MAX_SUMMARY_CHANGES`` config-change warnings, then plan approvals."""
    counts = severity_counts(findings)
    lines = [
        f"agent-practice-sprawl: {counts['fail']} fail, {counts['warn']} warn. See {log}"
    ]
    changes = [f for f in findings if f.kind == "config-change"]
    lines.extend(
        f"config-change {f.identity}: {f.detail}" for f in changes[:MAX_SUMMARY_CHANGES]
    )
    more = len(changes) - MAX_SUMMARY_CHANGES
    if more > 0:
        lines.append(f"and {more} more config-change warnings")
    lines.extend(_approval_lines(findings))
    return "\n".join(lines)


def block_reason(findings: Sequence[Finding], log: Path) -> str:
    """List only the FAIL findings; warnings are counted and left in the log."""
    shim = shlex.quote(str(SHIM))
    fails = [f for f in findings if f.severity == "fail"]
    warns = len(findings) - len(fails)
    fail_lines = render_text(fails, "enforce").splitlines()[:-1]
    counts = f"{len(fails)} fail, {warns} warn (enforce: blocking)."
    if warns:
        counts += f" The warnings are in {log}."
    advice: list[str] = []
    if any(f.kind != "module-budget" for f in fails):
        advice.append(
            f"Fix each FAIL, or run {shim} accept <section> <identity> "
            "--reason '<at least 5 words>' if the accountable overseer approves."
        )
    if any(f.kind == "module-budget" for f in fails):
        advice.append(
            "accept cannot take a module-budget FAIL: simplify the change, or ask "
            "the accountable overseer to raise that module's budget_lines in agent-practice-sprawl.toml."
        )
    return "\n".join([*fail_lines, *_approval_lines(findings), counts, *advice])
