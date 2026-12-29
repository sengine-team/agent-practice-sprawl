"""Anti-auto-growth guardrails: no-weakening gate, caps, batch review and expiry."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import load_baseline
from agent_practice_sprawl.config import load_config, previous_config_message
from agent_practice_sprawl.guardrails.charter_diff import Weakening
from agent_practice_sprawl.guardrails.expiry import (
    GuardrailError,
    expiry_findings,
    resolve_expiry,
)
from agent_practice_sprawl.guardrails.hard_limits import (
    check_accept_hard_limits,
    effective_hard_limit,
    hard_limit_findings,
    language_of,
)
from agent_practice_sprawl.guardrails.limits import (
    AcceptCheck,
    cap_findings,
    validate_accept,
)
from agent_practice_sprawl.guardrails.radar import (
    choose_window,
    radar_findings,
    register_cli,
)
from agent_practice_sprawl.guardrails.split_check import ModuleSplit
from agent_practice_sprawl.guardrails.splits import format_split_note
from agent_practice_sprawl.guardrails.weakening import (
    WeakeningReport,
    detect_weakenings,
    max_expiry_approved,
    weakening_digest,
    weakening_findings,
)
from agent_practice_sprawl.names import APPROVAL_CONTEXT_ENV, CONFIG
from agent_practice_sprawl.target import resolve_target

if TYPE_CHECKING:
    import argparse
    import datetime
    from collections.abc import Mapping
    from pathlib import Path

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.findings import Finding
    from agent_practice_sprawl.guardrails.radar import Subparsers
    from agent_practice_sprawl.records import Measurement

__all__ = [
    "GRANT_KINDS", "GUARDRAIL_NOTES", "AcceptCheck", "GuardrailCheck", "GuardrailContext",
    "GuardrailError", "ModuleSplit", "Weakening", "WeakeningReport", "add_arguments",
    "check_accept_hard_limits", "detect_weakenings", "effective_hard_limit",
    "expiry_approved", "guardrail_findings", "hard_limit_findings", "language_of",
    "parse_approval_grants", "prepare_accept", "render_split_check", "resolve_expiry",
    "split_check_command", "validate_accept", "weakening_digest",
]  # fmt: skip

GUARDRAIL_NOTES: Final = "guardrail-notes"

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
    expiring_within: str | None = None
    state_root: Path | None = None


@dataclass(frozen=True)
class GuardrailCheck:
    """Result of running all anti-auto-growth guardrails during ``check``."""

    findings: list[Finding]
    force_enforce: bool


def add_arguments(
    sub: Subparsers,
    check: argparse.ArgumentParser,
    acc: argparse.ArgumentParser,
    exc: argparse.ArgumentParser,
    split: argparse.ArgumentParser | None = None,
) -> None:
    """Attach the guardrail commands and options."""
    check.add_argument(
        "--approve-weakening",
        metavar="DIGEST",
        help="approve weakening digest (including max_expiry_days > 90)",
    )
    acc.add_argument("--expires", metavar="YYYY-MM-DD", help="ISO expiry (max 90d)")
    acc.add_argument(
        "--allow-batch", type=int, metavar="N", help="confirm wildcard exception batch"
    )
    exc.add_argument(
        "--expires",
        metavar="YYYY-MM-DD",
        help="ISO expiry for proposed entries (max 90d)",
    )
    if split is not None:
        split.add_argument("--format", choices=("text", "json"), default="text")
    register_cli(sub, check)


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


def expiry_approved(
    root: Path, cfg: Config, loaded: Baseline, grants: Mapping[str, str],
    *, state_root: Path | None = None,
) -> bool:  # fmt: skip
    """Return True when ``max_expiry_days`` is within 90 days or approved by ``grants``."""
    return max_expiry_approved(detect_weakenings(root, cfg, loaded, state_root=state_root), grants)  # fmt: skip


def prepare_accept(
    cfg: Config,
    loaded: Baseline,
    measurement: Measurement,
    req: AcceptCheck,
    grants: Mapping[str, str],
) -> datetime.date | None:
    """Resolve wildcard targets and validate an ``accept`` call against all guardrails."""
    targets = (
        sorted(
            set(measurement.counts.get(req.section, {}))
            - set(loaded.sections.get(req.section, {}))
        )
        if not req.explicit_identities
        else list(dict.fromkeys(req.explicit_identities))
    )
    resolved = replace(req, target_identities=targets, measurement=measurement)
    ok = (
        expiry_approved(req.root, cfg, loaded, grants, state_root=req.state_root)
        if req.root is not None
        else None
    )
    return validate_accept(cfg, loaded, resolved, grants, approved=ok)


def _split_dict(split: ModuleSplit) -> dict[str, object]:
    kids = [{"name": n, "budget_lines": b} for n, b in split.children]
    data: dict[str, object] = {
        "parent": split.parent,
        "children": kids,
        "before_budget": split.before_budget,
        "after_budget": split.after_budget,
        "delta": split.delta,
    }
    if split.reasons:
        data["reasons"] = list(split.reasons)
    return data


def render_split_check(report: WeakeningReport, fmt: str = "text") -> str:
    """Render verified splits and blocked raises/weakenings as text or JSON."""
    if fmt == "json":
        payload = {
            "ok": not report.items,
            "verified_splits": [_split_dict(s) for s in report.verified_splits],
            "blocked_splits": [_split_dict(s) for s in report.blocked_splits],
            "weakenings": [
                {"identity": w.identity, "before": w.before, "after": w.after}
                for w in report.items
            ],
            "digest": report.digest,
        }
        return json.dumps(payload, indent=2, sort_keys=True)

    def _parts(s: ModuleSplit) -> str:
        return " + ".join(f"{n} ({b})" for n, b in s.children)

    lines = [
        f"VERIFIED split {s.parent}: {_parts(s)} = {s.after_budget} <= {s.before_budget} (delta {f'{s.delta:+d}' if s.delta else '0'})"
        for s in report.verified_splits
    ]
    lines += [
        f"BLOCKED split {s.parent}: {_parts(s)} = {s.after_budget} vs {s.before_budget} ({'; '.join(s.reasons)})"
        for s in report.blocked_splits
    ]
    lines.extend(f"BLOCKED {w.identity}: {w.before} -> {w.after}" for w in report.items)
    if report.items:
        lines.append(
            f"{len(report.verified_splits)} verified split(s), {len(report.items)} blocked (digest {report.digest})"
        )
    elif report.verified_splits:
        net = sum(s.delta for s in report.verified_splits)
        delta = f"{net:+d}" if net else "0"
        lines.append(
            f"{len(report.verified_splits)} verified split(s) (net {delta} lines), 0 blocked"
        )
    else:
        lines.append("0 module splits, 0 blocked")
    return "\n".join(lines)


def split_check_command(args: argparse.Namespace) -> int:
    """Run the ``split-check`` CLI diagnostic against ``HEAD``."""
    target = resolve_target(args.root, getattr(args, "sidecar", None))
    app, cfg_root = target.app_root, target.state_root
    if (message := previous_config_message(cfg_root)) is not None:
        raise GuardrailError(message)
    if not (cfg_root / CONFIG).is_file():
        raise GuardrailError(f"no {CONFIG} in {cfg_root}")
    report = detect_weakenings(
        app, load_config(cfg_root), load_baseline(cfg_root), state_root=cfg_root
    )
    sys.stdout.write(render_split_check(report, args.format) + "\n")
    return 1 if report.items else 0


def guardrail_findings(ctx: GuardrailContext) -> GuardrailCheck:
    """Run no-weakening, cap and expiry guardrails and return findings plus enforce override."""
    report = detect_weakenings(ctx.root, ctx.cfg, ctx.loaded, state_root=ctx.state_root)
    if ctx.measurement is not None and report.verified_splits and not report.items:
        ctx.measurement.extra[GUARDRAIL_NOTES] = [
            format_split_note(s) for s in report.verified_splits
        ]
    weak_findings, force_enforce = weakening_findings(
        report, ctx.cfg.mode, ctx.grants, ctx.approve_weakening
    )
    hard = (
        hard_limit_findings(ctx.cfg, ctx.measurement)
        if ctx.measurement is not None
        else []
    )
    window = choose_window(ctx.expiring_within, ctx.cfg, None)
    near = window is not None
    expiry_ok = max_expiry_approved(report, ctx.grants, ctx.approve_weakening)
    findings = [
        *hard,
        *weak_findings,
        *cap_findings(ctx.cfg, ctx.prepared),
        *expiry_findings(ctx.cfg, ctx.prepared, ctx.today, approved=expiry_ok),
        *radar_findings(
            ctx.cfg, ctx.prepared, ctx.today, window, ctx.measurement, near=near
        ),
    ]
    return GuardrailCheck(findings, force_enforce)
