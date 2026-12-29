"""Expiry dates of accepted regressions: how long, and which are late or missing."""

from __future__ import annotations

import datetime
from itertools import chain
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import DEFAULT_MAX_EXPIRY_DAYS
from agent_practice_sprawl.findings import Finding

if TYPE_CHECKING:
    from collections.abc import Iterator

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config import Config

EXCEPTION_SECTION: Final = "exceptions"
ISO_DATE_LEN: Final = len("YYYY-MM-DD")


class GuardrailError(ValueError):
    """Raised when an accept or propose operation breaks an anti-auto-growth guardrail."""


def parse_expiry_date(raw: str, label: str = "--expires") -> datetime.date:
    """Parse an ISO ``YYYY-MM-DD`` expiry date, raising ``GuardrailError`` on bad input."""
    if len(raw) == ISO_DATE_LEN:
        try:
            return datetime.date.fromisoformat(raw)
        except ValueError:
            pass
    raise GuardrailError(f"{label} must be an ISO YYYY-MM-DD date, got {raw!r}")


def expiry_day_limit(cfg: Config, approved: bool) -> int:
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
    max_days = expiry_day_limit(cfg, approved)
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


def _exception_findings(
    cfg: Config, today: datetime.date, max_days: int
) -> Iterator[Finding | None]:
    kind = "exception-expiry"
    for item in cfg.exceptions:
        if item.expires is None:
            yield _missing_expiry(kind, item.edge, cfg.mode)
        else:
            yield _check_expiry_bounds(kind, item.edge, item.expires, today, max_days)


def _accepted_findings(
    cfg: Config, baseline: Baseline, today: datetime.date, max_days: int
) -> Iterator[Finding | None]:
    kind = "accepted-expiry"
    accepted = (
        (section, f"{section}/{ident}", entry.expires)
        for section, ids in sorted(baseline.sections.items())
        for ident, entry in sorted(ids.items())
        if entry.accepted is not None
    )
    for section, where, expires in accepted:
        if expires is not None:
            day = datetime.date.fromisoformat(expires)
            yield _check_expiry_bounds(kind, where, day, today, max_days)
        elif section != EXCEPTION_SECTION:
            yield _missing_expiry(kind, where, cfg.mode)


def expiry_findings(
    cfg: Config, baseline: Baseline, today: datetime.date, *, approved: bool = False
) -> list[Finding]:
    """Check mandatory expiry dates and lifetimes on ``[[exception]]`` and accepted entries."""
    max_days = expiry_day_limit(cfg, approved)
    found = chain(
        _exception_findings(cfg, today, max_days),
        _accepted_findings(cfg, baseline, today, max_days),
    )
    return [finding for finding in found if finding is not None]
