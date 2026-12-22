"""Exception caps, accepted-regression caps, batch review and mandatory expiry checks."""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import DEFAULT_MAX_EXPIRY_DAYS
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.guardrails.hard_limits import check_accept_hard_limits
from agent_practice_sprawl.names import APPROVAL_CONTEXT_ENV

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.records import Measurement

EXCEPTION_SECTION: Final = "exceptions"
ISO_DATE_LEN: Final = len("YYYY-MM-DD")


class GuardrailError(ValueError):
    """Raised when an accept or propose operation breaks an anti-auto-growth guardrail."""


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


def parse_expiry_date(raw: str, label: str = "--expires") -> datetime.date:
    """Parse an ISO ``YYYY-MM-DD`` expiry date, raising ``GuardrailError`` on bad input."""
    if len(raw) == ISO_DATE_LEN:
        try:
            return datetime.date.fromisoformat(raw)
        except ValueError:
            pass
    raise GuardrailError(f"{label} must be an ISO YYYY-MM-DD date, got {raw!r}")


def _max_days(cfg: Config, approved: bool) -> int:
    val = cfg.guardrails.max_expiry_days
    return val if approved else min(val, DEFAULT_MAX_EXPIRY_DAYS)


def resolve_expiry(
    cfg: Config,
    today: datetime.date,
    raw: str | None,
    *,
    label: str = "--expires",
    approved: bool = False,
) -> datetime.date:
    """Return a validated expiry date from ``raw`` or ``default_expiry_days``."""
    max_days = _max_days(cfg, approved)
    who = "default_expiry_days" if raw is None else label
    chosen = (
        today + datetime.timedelta(days=cfg.guardrails.default_expiry_days)
        if raw is None
        else parse_expiry_date(raw, label)
    )
    if chosen < today:
        raise GuardrailError(
            f"{who} ({chosen.isoformat()}) must be on or after today ({today.isoformat()})"
        )
    if (chosen - today).days > max_days:
        capped = (
            cfg.guardrails.max_expiry_days > DEFAULT_MAX_EXPIRY_DAYS and not approved
        )
        note = " hard limit; explicit weakening approval required" if capped else ""
        latest = (today + datetime.timedelta(days=max_days)).isoformat()
        raise GuardrailError(
            f"{who} ({chosen.isoformat()}) exceeds max_expiry_days ({max_days}{note}; latest allowed is {latest})"
        )
    return chosen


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


def _check_expiry_bounds(
    kind: str,
    identity: str,
    expires: datetime.date,
    today: datetime.date,
    max_days: int,
) -> Finding | None:
    if today > expires:
        what = "[[exception]]" if kind == "exception-expiry" else "accepted regression"
        msg = f"{what} expired on {expires.isoformat()}; remove or fix it, or renew with overseer approval"
        return Finding(kind, identity, msg, "fail")
    if (expires - today).days > max_days:
        msg = f"expires {expires.isoformat()} exceeds max_expiry_days ({max_days}); shorten expires or get overseer approval to raise [guardrails] max_expiry_days"
        return Finding(kind, identity, msg, "fail")
    return None


def _missing_expiry(kind: str, identity: str, mode: str) -> Finding:
    enf = mode == "enforce"
    if kind == "exception-expiry":
        tail = (
            "migration required: add expires = YYYY-MM-DD to this [[exception]] in agent-practice-sprawl.toml"
            if enf
            else "add expires = YYYY-MM-DD before switching to enforce mode"
        )
        detail = f"missing expires date (YYYY-MM-DD); {tail}"
    else:
        tail = (
            "migration required: fix the regression or re-accept with --expires YYYY-MM-DD"
            if enf
            else "re-accept with --expires before switching to enforce mode"
        )
        detail = f"accepted regression has no expires date (YYYY-MM-DD); {tail}"
    return Finding(kind, identity, detail, "fail" if enf else "warn")


def expiry_findings(
    cfg: Config, baseline: Baseline, today: datetime.date, *, approved: bool = False
) -> list[Finding]:
    """Check mandatory expiry dates and lifetimes on ``[[exception]]`` and accepted entries."""
    findings: list[Finding] = []
    max_days = _max_days(cfg, approved)
    for item in cfg.exceptions:
        if item.expires is None:
            findings.append(_missing_expiry("exception-expiry", item.edge, cfg.mode))
        elif hit := _check_expiry_bounds(
            "exception-expiry", item.edge, item.expires, today, max_days
        ):
            findings.append(hit)
    for section, ids in sorted(baseline.sections.items()):
        for ident, entry in sorted(ids.items()):
            if entry.accepted is None:
                continue
            where = f"{section}/{ident}"
            if entry.expires is None:
                if section != EXCEPTION_SECTION:
                    findings.append(_missing_expiry("accepted-expiry", where, cfg.mode))
            elif hit := _check_expiry_bounds(
                "accepted-expiry",
                where,
                datetime.date.fromisoformat(entry.expires),
                today,
                max_days,
            ):
                findings.append(hit)
    return findings


def _validate_exception_accept(cfg: Config, req: AcceptCheck, approved: bool) -> None:
    if len(cfg.exceptions) > cfg.guardrails.max_exceptions:
        raise GuardrailError(
            f"{len(cfg.exceptions)} [[exception]] entries exceed max_exceptions ({cfg.guardrails.max_exceptions})"
        )
    if req.expires_raw is not None:
        _ = resolve_expiry(cfg, req.today, req.expires_raw, approved=approved)
    by_edge = {item.edge: item for item in cfg.exceptions}
    max_days = _max_days(cfg, approved)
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
