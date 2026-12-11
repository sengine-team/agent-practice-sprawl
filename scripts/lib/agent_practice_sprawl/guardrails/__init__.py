"""Anti-auto-growth guardrails: no-weakening gate, caps, batch review and expiry."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.guardrails.config_diff import Weakening
from agent_practice_sprawl.guardrails.hard_limits import (
    check_accept_hard_limits,
    effective_hard_limit,
    hard_limit_findings,
    language_of,
)
from agent_practice_sprawl.guardrails.limits import (
    AcceptCheck,
    GuardrailError,
    cap_findings,
    expiry_findings,
    resolve_expiry,
    validate_accept,
)
from agent_practice_sprawl.guardrails.weakening import (
    WeakeningReport,
    detect_weakenings,
    weakening_digest,
    weakening_findings,
)
from agent_practice_sprawl.names import APPROVAL_CONTEXT_ENV

if TYPE_CHECKING:
    import argparse
    import datetime
    from collections.abc import Mapping
    from pathlib import Path

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.findings import Finding
    from agent_practice_sprawl.records import Measurement

__all__ = [
    "GRANT_KINDS",
    "AcceptCheck",
    "GuardrailCheck",
    "GuardrailContext",
    "GuardrailError",
    "Weakening",
    "WeakeningReport",
    "add_arguments",
    "check_accept_hard_limits",
    "detect_weakenings",
    "effective_hard_limit",
    "guardrail_findings",
    "hard_limit_findings",
    "language_of",
    "parse_approval_grants",
    "prepare_accept",
    "resolve_expiry",
    "validate_accept",
    "weakening_digest",
]

GRANT_KINDS: Final = frozenset(
    {"plan-budget", "redesign", "limit-weakening", "batch-accept"}
)


@dataclass(frozen=True)
class GuardrailContext:
    """Inputs needed to evaluate all anti-auto-growth guardrails during ``check``."""

    root: Path
    cfg: Config
    loaded: Baseline
    prepared: Baseline
    today: datetime.date
    measurement: Measurement | None = None
    grants: Mapping[str, str] = field(default_factory=dict[str, str])
    approve_weakening: str | None = None


@dataclass(frozen=True)
class GuardrailCheck:
    """Result of running all anti-auto-growth guardrails during ``check``."""

    findings: list[Finding]
    force_enforce: bool


def add_arguments(
    check: argparse.ArgumentParser,
    acc: argparse.ArgumentParser,
    exc: argparse.ArgumentParser,
) -> None:
    """Attach guardrail CLI options to the ``check``, ``accept`` and ``exceptions`` parsers."""
    check.add_argument(
        "--approve-weakening", metavar="DIGEST", help="approve weakening digest vs HEAD"
    )
    acc.add_argument("--expires", metavar="YYYY-MM-DD", help="ISO expiry date")
    acc.add_argument(
        "--allow-batch",
        type=int,
        metavar="N",
        help="confirm wildcard exception batch size",
    )
    exc.add_argument(
        "--expires", metavar="YYYY-MM-DD", help="ISO expiry date for proposed entries"
    )


def parse_approval_grants(text: str) -> dict[str, str]:
    """Parse ``AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT`` lines into ``scope -> approver``."""
    grants: dict[str, str] = {}
    for line in text.splitlines():
        scope, separator, overseer = line.rpartition("=")
        kind, _, target = scope.partition(":")
        valid_scope = bool(separator and target.strip()) and kind in GRANT_KINDS
        valid_id = overseer.split() == [overseer] and ":" not in overseer
        if not valid_scope or not valid_id or scope in grants:
            raise GuardrailError(
                f"{APPROVAL_CONTEXT_ENV} needs one unique plan-budget:<plan-path>=<id>, "
                "redesign:<module>=<id>, limit-weakening:<digest|key>=<id>, "
                "or batch-accept:<section>=<id> grant per line"
            )
        grants[scope] = overseer
    return grants


def prepare_accept(
    cfg: Config,
    loaded: Baseline,
    measurement: Measurement,
    req: AcceptCheck,
    grants: Mapping[str, str],
) -> datetime.date | None:
    """Resolve wildcard targets and validate an ``accept`` call against all guardrails."""
    measured = measurement.counts.get(req.section, {})
    known = loaded.sections.get(req.section, {})
    targets = (
        sorted(set(measured) - set(known))
        if not req.explicit_identities
        else list(dict.fromkeys(req.explicit_identities))
    )
    resolved = AcceptCheck(
        req.section,
        req.explicit_identities,
        targets,
        req.allow_batch,
        req.expires_raw,
        req.today,
        measurement,
    )
    return validate_accept(cfg, loaded, resolved, grants)


def guardrail_findings(ctx: GuardrailContext) -> GuardrailCheck:
    """Run no-weakening, cap and expiry guardrails and return findings plus enforce override."""
    report = detect_weakenings(ctx.root, ctx.cfg, ctx.loaded)
    weak_findings, force_enforce = weakening_findings(
        report, ctx.cfg.mode, ctx.grants, ctx.approve_weakening
    )
    hard = (
        hard_limit_findings(ctx.cfg, ctx.measurement)
        if ctx.measurement is not None
        else []
    )
    findings = [
        *hard,
        *weak_findings,
        *cap_findings(ctx.cfg, ctx.prepared),
        *expiry_findings(ctx.cfg, ctx.prepared, ctx.today),
    ]
    return GuardrailCheck(findings, force_enforce)
