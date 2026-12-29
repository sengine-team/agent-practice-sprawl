"""The commands that only read: ``status``, ``measure``, ``audit``, ``exceptions`` and the linters."""

from __future__ import annotations

import datetime
import json
import sys
from typing import TYPE_CHECKING

from agent_practice_sprawl.audit.report import (
    audit_to_dict,
    format_audit_text,
)
from agent_practice_sprawl.audit.run import run_audit
from agent_practice_sprawl.baseline import load_baseline
from agent_practice_sprawl.checks.exceptions import proposed_exceptions
from agent_practice_sprawl.checks.measurement import measurement_to_json
from agent_practice_sprawl.commands.common import (
    EXIT_OK,
    EXIT_REGRESSION,
    CliError,
    approval_grants,
    checked_config,
    measure_target,
    target_of,
)
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.decisions.lint import lint_adrs
from agent_practice_sprawl.findings import judged_sections
from agent_practice_sprawl.guardrails import expiry_approved, resolve_expiry
from agent_practice_sprawl.init.excluded import render_status
from agent_practice_sprawl.inspect.architecture import warm_symbols
from agent_practice_sprawl.plans import branch_base, plan_findings
from agent_practice_sprawl.ratchet.preparation import prepared_baseline
from agent_practice_sprawl.shscan import sh_scan

if TYPE_CHECKING:
    import argparse


def status_command(args: argparse.Namespace) -> int:
    target = target_of(args)
    cfg, loaded = checked_config(target.state_root), load_baseline(target.state_root)
    sys.stdout.write(render_status(target, cfg, loaded, args.format) + "\n")
    return EXIT_OK


def plan_lint_command(args: argparse.Namespace) -> int:
    target = target_of(args)
    app, state = target.app_root, target.state_root
    grants, cfg = approval_grants(app, state), checked_config(state)
    base = None if args.all else branch_base(state, cfg)
    findings, note = plan_findings(state, cfg, base, grants, app)
    if note is not None:
        sys.stderr.write(note + "\n")
    for finding in findings:
        label = "" if finding.severity == "fail" else "warning: "
        sys.stdout.write(f"{finding.identity}: {label}{finding.detail}\n")
    return EXIT_REGRESSION if any(f.severity == "fail" for f in findings) else EXIT_OK


def adr_lint_command(args: argparse.Namespace) -> int:
    state = target_of(args).state_root
    lines = lint_adrs(state, checked_config(state))
    sys.stdout.writelines(f"{line}\n" for line in lines)
    return EXIT_REGRESSION if lines else EXIT_OK


def warm_command(args: argparse.Namespace) -> int:
    """Cache the grammars, so later checks need no network."""
    result = warm_symbols(target_of(args).app_root)
    if not result.ok:
        raise CliError(f"warm failed: {result.error}")
    sys.stdout.write(result.stdout)
    return EXIT_OK


def exceptions_command(args: argparse.Namespace) -> int:
    """List the exceptions, or print TOML for the new edges to review (decision 53)."""
    target = target_of(args)
    app, state = target.app_root, target.state_root
    cfg = checked_config(state)
    propose: bool = args.propose
    reason: str = args.reason
    if not propose:
        for item in cfg.exceptions:
            exp = f" (expires {item.expires.isoformat()})" if item.expires else ""
            sys.stdout.write(f"{item.since.isoformat()}{exp} {item.edge}: {item.reason}\n")  # fmt: skip
        return EXIT_OK
    loaded = load_baseline(state)
    m = measure_target(target, cfg, baseline=loaded)
    if "edges" not in judged_sections(m):
        why = m.unavailable.get("graph", "not judged")
        raise CliError(f"the import graph did not run: {why}")
    prepared, _seeded, _normalized = prepared_baseline(target, loaded, m, cfg)
    new = sorted(f.identity for f in compare(m, prepared, cfg) if f.kind == "edges")
    today = datetime.date.today()
    ok = expiry_approved(app, cfg, loaded, approval_grants(app, state), state_root=state)  # fmt: skip
    expires = resolve_expiry(cfg, today, args.expires, approved=ok)
    sys.stdout.write(proposed_exceptions(new, reason, today, expires))
    return EXIT_OK


def measure_command(args: argparse.Namespace) -> int:
    target = target_of(args)
    m = measure_target(
        target,
        checked_config(target.state_root),
        budget_s=args.budget_seconds,
    )
    sys.stdout.write(json.dumps(measurement_to_json(m), indent=2, sort_keys=True) + "\n")  # fmt: skip
    return EXIT_OK


def sh_scan_command(args: argparse.Namespace) -> int:
    args.root = target_of(args).app_root
    return sh_scan(args)


def audit_command(args: argparse.Namespace) -> int:
    target = target_of(args)
    cfg = checked_config(target.state_root)
    report = run_audit(target.app_root, cfg, top=args.top)
    if args.format == "json":
        sys.stdout.write(json.dumps(audit_to_dict(report), indent=2) + "\n")
    else:
        sys.stdout.write(format_audit_text(report, top=args.top))
    return EXIT_OK
