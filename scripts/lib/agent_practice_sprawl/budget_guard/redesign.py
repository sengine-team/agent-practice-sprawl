"""Require a dated approval in a plan after two budget raises within 30 days."""

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.budget_guard.raises import due_modules, read_raises
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.gitcalls import Deadline, run_git
from agent_practice_sprawl.planlint import all_plans
from agent_practice_sprawl.planmarkdown import unfenced

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from agent_practice_sprawl.config import Config

PREFIX: Final = "Owner approved redesign of"
DELEGATED_PREFIX: Final = "Overseer approved redesign of"
FORMAT: Final = (
    f'{PREFIX} <module>: <YYYY-MM-DD>: "<quote>" or '
    f'{DELEGATED_PREFIX} <module>: <id>: <YYYY-MM-DD>: "<quote>"'
)
APPROVAL: Final = re.compile(
    r"(?P<role>Owner|Overseer) approved redesign of (?P<module>[^:]+): "
    r'(?:(?P<overseer>[^:\s]+): )?(?P<day>\d{4}-\d{2}-\d{2}): "[^"]*[^"\s][^"]*"'
)
BASE_SECONDS: Final = 5.0


def _approval_lines(text: str) -> list[str]:
    return [
        line.strip()
        for _, line in unfenced(text)
        if line.strip().startswith((PREFIX, DELEGATED_PREFIX))
    ]


def _parse(line: str) -> tuple[str, date, str | None] | None:
    if (found := APPROVAL.fullmatch(line)) is None:
        return None
    overseer = found["overseer"]
    if (found["role"] == "Overseer") != (overseer is not None):
        return None
    try:
        return found["module"], date.fromisoformat(found["day"]), overseer
    except ValueError:
        return None


def _base_lines(root: Path, since: str, path: str, deadline: Deadline) -> set[str]:
    out = run_git(root, "show", f"{since}:./{path}", deadline=deadline)
    text = "" if out is None else out.decode("utf-8", errors="replace")
    return set(_approval_lines(text))


def _plan_findings(
    root: Path, cfg: Config, since: str
) -> tuple[list[tuple[str, date, str | None]], list[Finding]]:
    approvals: list[tuple[str, date, str | None]] = []
    findings: list[Finding] = []
    severity = cfg.section_severity.get("redesign-due", "fail")
    budget = Deadline(BASE_SECONDS)
    for path in all_plans(root, cfg.plan_globs):
        try:
            text = (root / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not (lines := _approval_lines(text)):
            continue
        base = _base_lines(root, since, path, budget)
        for line in lines:
            if (parsed := _parse(line)) is None:
                detail = f"malformed approval line {line!r}; the format is {FORMAT}"
                findings.append(Finding("redesign-due", path, detail, severity))
                continue
            approvals.append(parsed)
            if line not in base:
                detail = f"approval added or changed: {line}"
                findings.append(Finding("redesign-approval", path, detail, "warn"))
    return approvals, findings


def redesign_findings(
    root: Path,
    cfg: Config,
    since: str,
    today: date,
    grants: Mapping[str, str] | None = None,
) -> list[Finding]:
    """Report each module raised twice within 30 days that has no later approval."""
    history = read_raises(root, today)
    findings: list[Finding] = []
    severity = cfg.section_severity.get("redesign-due", "fail")
    if history.note is not None:
        detail = f"raise history not fully read: {history.note}"
        findings.append(Finding("redesign-due", "history", detail, "warn"))
    approvals, plan_findings = _plan_findings(root, cfg, since)
    findings += plan_findings
    scopes = grants or {}
    authorized = [
        (module, day)
        for module, day, overseer in approvals
        if overseer in (None, scopes.get(f"redesign:{module}"))
    ]
    known = {module.name for module in cfg.modules}
    for module, (earlier, later) in sorted(due_modules(history.raises).items()):
        if module not in known:
            continue
        if any(m == module and day >= later.day for m, day in authorized):
            continue
        detail = f"budget_lines raised on {earlier.day} and {later.day}, within 30 days: redesign due; record a dated approval in a plan from the owner or the overseer granted this module by the workflow"
        findings.append(Finding("redesign-due", module, detail, severity))
    return findings
