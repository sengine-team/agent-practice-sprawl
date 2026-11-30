"""A module raised twice within 30 days fails until a plan holds the owner's approval line.

The line, outside code fences, is ``Owner approved redesign of <module>: <YYYY-MM-DD>: "<words>"``
dated on or after the second raise. A malformed line fails; one new since the branch base warns.
"""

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
    from pathlib import Path

    from agent_practice_sprawl.config import Config

PREFIX: Final = "Owner approved redesign of"
FORMAT: Final = f'{PREFIX} <module>: <YYYY-MM-DD>: "<the owner\'s words>"'
APPROVAL: Final = re.compile(
    rf'{PREFIX} (?P<module>[^:]+): (?P<day>\d{{4}}-\d{{2}}-\d{{2}}): "(?P<words>[^"]*\S[^"]*)"'
)
BASE_SECONDS: Final = 5.0


def _approval_lines(text: str) -> list[str]:
    return [
        line.strip() for _, line in unfenced(text) if line.strip().startswith(PREFIX)
    ]


def _parse(line: str) -> tuple[str, date] | None:
    if (found := APPROVAL.fullmatch(line)) is None:
        return None
    try:
        return found["module"], date.fromisoformat(found["day"])
    except ValueError:
        return None


def _base_lines(root: Path, since: str, path: str, deadline: Deadline) -> set[str]:
    out = run_git(root, "show", f"{since}:./{path}", deadline=deadline)
    text = "" if out is None else out.decode("utf-8", errors="replace")
    return set(_approval_lines(text))


def _plan_findings(
    root: Path, cfg: Config, since: str
) -> tuple[list[tuple[str, date]], list[Finding]]:
    approvals: list[tuple[str, date]] = []
    findings: list[Finding] = []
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
                findings.append(Finding("redesign-due", path, detail, "fail"))
                continue
            approvals.append(parsed)
            if line not in base:
                detail = f"owner approval added or changed: {line}"
                findings.append(Finding("redesign-approval", path, detail, "warn"))
    return approvals, findings


def redesign_findings(
    root: Path, cfg: Config, since: str, today: date
) -> list[Finding]:
    """Fail each module raised twice within 30 days that has no later approval."""
    history = read_raises(root, today)
    findings: list[Finding] = []
    if history.note is not None:
        detail = f"raise history not fully read: {history.note}"
        findings.append(Finding("redesign-due", "history", detail, "warn"))
    approvals, plan_findings = _plan_findings(root, cfg, since)
    findings += plan_findings
    known = {module.name for module in cfg.modules}
    for module, (earlier, later) in sorted(due_modules(history.raises).items()):
        if module not in known:
            continue
        if any(m == module and day >= later.day for m, day in approvals):
            continue
        detail = f"budget_lines raised on {earlier.day} and {later.day}, within 30 days: redesign due; record '{PREFIX} {module}: <date>: \"<words>\"' in a plan"
        findings.append(Finding("redesign-due", module, detail, "fail"))
    return findings
