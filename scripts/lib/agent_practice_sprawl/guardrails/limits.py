"""Exception caps, accepted-regression caps, batch review and mandatory expiry checks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.guardrails.expiry import (
    EXCEPTION_SECTION,
    GuardrailError,
    expiry_day_limit,
    resolve_expiry,
)
from agent_practice_sprawl.guardrails.hard_limits import check_accept_hard_limits
from agent_practice_sprawl.names import APPROVAL_CONTEXT_ENV

if TYPE_CHECKING:
    import datetime
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.records import Measurement


@dataclass(frozen=True)
class AcceptCheck:
    """Inputs for validating one ``accept`` call against caps, batch review and expiry."""

    section: str
    explicit_identities: Sequence[str]
    target_identities: Sequence[str]
    allow_batch: int | None
    expires_raw: str | None
    today: datetime.date
    measurement: Measurement | None = None
    root: Path | None = None
    state_root: Path | None = None


def accepted_regression_count(baseline: Baseline) -> int:
    """Count accepted baseline entries across non-``exceptions`` sections."""
    return sum(
        1
        for section, ids in baseline.sections.items()
        if section != EXCEPTION_SECTION
        for entry in ids.values()
        if entry.accepted is not None
    )


def cap_findings(cfg: Config, baseline: Baseline) -> list[Finding]:
    """Report when configured exception or accepted-regression caps are exceeded."""
    findings: list[Finding] = []
    exc_count, max_exc = len(cfg.exceptions), cfg.guardrails.max_exceptions
    if exc_count > max_exc:
        msg = f"{exc_count} [[exception]] entries exceed max_exceptions ({max_exc}); remove stale or temporary exceptions or get overseer approval to raise [guardrails] max_exceptions"
        findings.append(Finding("exception-cap", EXCEPTION_SECTION, msg, "fail"))
    acc_count, max_acc = (
        accepted_regression_count(baseline),
        cfg.guardrails.max_accepted,
    )
    if acc_count > max_acc:
        msg = f"{acc_count} accepted regressions exceed max_accepted ({max_acc}); fix regressions or get overseer approval to raise [guardrails] max_accepted"
        severity = cfg.section_severity.get("accepted-cap", "fail")
        findings.append(Finding("accepted-cap", "baseline", msg, severity))
    return findings


def _validate_exception_accept(cfg: Config, req: AcceptCheck, approved: bool) -> None:
    if len(cfg.exceptions) > cfg.guardrails.max_exceptions:
        raise GuardrailError(
            f"{len(cfg.exceptions)} [[exception]] entries exceed max_exceptions ({cfg.guardrails.max_exceptions})"
        )
    if req.expires_raw is not None:
        _ = resolve_expiry(cfg, req.today, req.expires_raw, approved=approved)
    by_edge = {item.edge: item for item in cfg.exceptions}
    max_days = expiry_day_limit(cfg, approved)
    for edge in req.target_identities:
        if (item := by_edge.get(edge)) is None:
            continue
        if item.expires is None:
            if cfg.mode == "enforce":
                raise GuardrailError(
                    f"cannot accept [[exception]] {edge} in enforce mode without an expires date"
                )
            continue
        if req.today > item.expires:
            raise GuardrailError(
                f"cannot accept [[exception]] {edge}: already expired on {item.expires.isoformat()}"
            )
        if (item.expires - req.today).days > max_days:
            raise GuardrailError(
                f"cannot accept [[exception]] {edge}: expires {item.expires.isoformat()} exceeds max_expiry_days ({max_days})"
            )


def validate_accept(
    cfg: Config,
    baseline: Baseline,
    req: AcceptCheck,
    grants: Mapping[str, str],
    *,
    approved: bool | None = None,
) -> datetime.date | None:
    """Enforce hard limits, batch-review, caps and expiry on ``accept``; return the entry expiry date."""
    ok = (
        "limit-weakening:guardrails.max_expiry_days" in grants
        if approved is None
        else approved
    )
    if req.measurement is not None:
        check_accept_hard_limits(
            cfg, req.measurement, req.section, req.target_identities, GuardrailError
        )
    count = len(req.target_identities)
    if not req.explicit_identities and count > 1 and req.allow_batch != count:
        raise GuardrailError(
            f"refusing silent batch acceptance of {count} {req.section}; list each identity "
            f"explicitly or pass --allow-batch {count} after reviewing every entry"
        )
    max_batch = cfg.guardrails.max_batch_accept
    if count > max_batch and f"batch-accept:{req.section}" not in grants:
        raise GuardrailError(
            f"cannot accept {count} entries in one batch (max_batch_accept is {max_batch}); "
            f"accept fewer at a time or supply {APPROVAL_CONTEXT_ENV}='batch-accept:{req.section}=<approver>'"
        )
    if req.section == EXCEPTION_SECTION:
        _validate_exception_accept(cfg, req, ok)
        return None
    existing = baseline.sections.get(req.section, {})
    newly_accepted = sum(
        1
        for ident in req.target_identities
        if ident not in existing or existing[ident].accepted is None
    )
    projected = accepted_regression_count(baseline) + newly_accepted
    if projected > cfg.guardrails.max_accepted:
        raise GuardrailError(
            f"accepting {newly_accepted} entries would reach {projected} accepted regressions, "
            f"exceeding max_accepted ({cfg.guardrails.max_accepted})"
        )
    return resolve_expiry(cfg, req.today, req.expires_raw, approved=ok)
