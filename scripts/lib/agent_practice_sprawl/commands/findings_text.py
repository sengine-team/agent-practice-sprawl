"""Print findings: every failure, and the warnings summed up by kind."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.findings import Finding
MAX_WARNS_PER_KIND: Final = 5
NEVER_OMITTED: Final = frozenset({"tool-unavailable"})
"""A check that did not run must not look like one that found nothing."""
_BUDGET_RE: Final = re.compile(r"(\d+)\s+lines of budget\s+(\d+)")
_DAYS_LEFT_RE: Final = re.compile(r"\((\d+)\s+days? left\)")
_PCT_RE: Final = re.compile(r"(\d+(?:\.\d+)?)%\s+of\b")
_NUMBER_RE: Final = re.compile(r"\b(\d+)\b")


def _finding_line(finding: Finding) -> str:
    return f"{finding.severity.upper()} {finding.kind} {finding.identity}: {finding.detail}"


def _warn_rank(finding: Finding) -> tuple[float, int, str, str]:
    if budget := _BUDGET_RE.search(finding.detail):
        used, limit = int(budget.group(1)), int(budget.group(2))
        ratio = used / limit if limit > 0 else float("inf")
        return (-ratio, -used, finding.identity, finding.detail)
    if days := _DAYS_LEFT_RE.search(finding.detail):
        left = int(days.group(1))
        return (float(left), left, finding.identity, finding.detail)
    if pct := _PCT_RE.search(finding.detail):
        ratio = float(pct.group(1))
        first = _NUMBER_RE.search(finding.detail)
        count = int(first.group(1)) if first else 0
        return (-ratio, -count, finding.identity, finding.detail)
    if number := _NUMBER_RE.search(finding.detail):
        value = int(number.group(1))
        return (-float(value), -value, finding.identity, finding.detail)
    return (0.0, 0, finding.identity, finding.detail)


def format_findings(
    findings: Sequence[Finding],
    *,
    all_warnings: bool = False,
    max_warns_per_kind: int = MAX_WARNS_PER_KIND,
) -> list[str]:
    """Format FAILs in full and WARN lines summarized by kind unless ``all_warnings``."""
    if max_warns_per_kind < 1:
        raise ValueError("max_warns_per_kind must be >= 1")
    if all_warnings:
        return [_finding_line(f) for f in findings]
    lines = [_finding_line(f) for f in findings if f.severity == "fail"]
    by_kind: dict[str, list[Finding]] = {}
    for finding in findings:
        if finding.severity != "fail":
            by_kind.setdefault(finding.kind, []).append(finding)
    omitted = 0
    for kind in sorted(by_kind):
        group = by_kind[kind]
        if len(group) <= max_warns_per_kind or kind in NEVER_OMITTED:
            lines.extend(_finding_line(f) for f in group)
        else:
            lines.append(
                f"WARN {kind} ({len(group)} warnings, showing top {max_warns_per_kind}):"
            )
            ranked = sorted(group, key=_warn_rank)
            lines.extend(_finding_line(f) for f in ranked[:max_warns_per_kind])
            omitted += len(group) - max_warns_per_kind
    if omitted > 0:
        noun = "line" if omitted == 1 else "lines"
        lines.append(
            f"{omitted} more WARN {noun} omitted; pass --all-warnings or --verbose to show all"
        )
    return lines
