"""The ``check`` command."""

from __future__ import annotations

import datetime
import sys
from typing import TYPE_CHECKING

from agent_practice_sprawl.baseline import load_baseline
from agent_practice_sprawl.budget_guard import budget_guard_findings
from agent_practice_sprawl.checks.exceptions import EXCEPTION_SECTION
from agent_practice_sprawl.commands.common import (
    EXIT_OK,
    EXIT_REGRESSION,
    approval_grants,
    checked_config,
    measure_target,
    target_of,
)
from agent_practice_sprawl.commands.config_history import config_changes
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.commands.report import (
    info_notes,
    render_json,
    render_runtimes,
    render_text,
    with_fixes,
)
from agent_practice_sprawl.config import BOUNDARY_EDGE_SECTIONS
from agent_practice_sprawl.decisions.lint import adr_findings
from agent_practice_sprawl.diffsize.budget import (
    DIFF_NOTE_KEY,
    check_diff,
)
from agent_practice_sprawl.edgecheck import edge_findings
from agent_practice_sprawl.findings import Finding, sort_key
from agent_practice_sprawl.guardrails import GuardrailContext, guardrail_findings
from agent_practice_sprawl.plans import PLAN_NOTE_KEY, branch_base, plan_findings
from agent_practice_sprawl.ratchet.preparation import prepared_baseline
from agent_practice_sprawl.ratchet.saving import save_improved
from agent_practice_sprawl.ratchet.update import improve
from agent_practice_sprawl.rulegen import cli as rules

if TYPE_CHECKING:
    import argparse

    from agent_practice_sprawl.config import Mode
    from agent_practice_sprawl.records import Measurement


def _emit_check(
    args: argparse.Namespace, findings: list[Finding], m: Measurement, mode: Mode
) -> None:
    if args.format == "json":
        sys.stdout.write(render_json(findings, m) + "\n")
        return
    all_warns = bool(args.all_warnings or args.verbose)
    sys.stdout.write(render_text(findings, mode, info_notes(m), all_warnings=all_warns) + "\n")  # fmt: skip
    if args.verbose:
        sys.stdout.write(render_runtimes(m) + "\n")


def check_command(args: argparse.Namespace) -> int:
    target = target_of(args)
    app, state = target.app_root, target.state_root
    grants = approval_grants(app, state)
    cfg, loaded = checked_config(state), load_baseline(state)
    m = measure_target(
        target, cfg, full=args.full, baseline=loaded, budget_s=args.budget_seconds
    )
    prepared, seeded, normalized = prepared_baseline(
        target, loaded, m, cfg, saved=args.update
    )
    diff_base = branch_base(app, cfg)
    plan_base = diff_base if state == app else branch_base(state, cfg)
    plans, plan_note = plan_findings(state, cfg, plan_base, grants, app)
    if plan_note is not None:
        m.extra[PLAN_NOTE_KEY] = plan_note
    diff_sha = None if diff_base.found is None else diff_base.found[1]
    plan_sha = None if plan_base.found is None else plan_base.found[1]
    diff, diff_note = check_diff(app, cfg, diff_sha, slow=diff_base.slow)
    if diff_note is not None:
        m.extra[DIFF_NOTE_KEY] = diff_note
    judged = [*compare(m, prepared, cfg), *seeded, *edge_findings(m), *rules.native_rule_findings(m)]  # fmt: skip
    judged.sort(key=sort_key)
    live_imports = improve(
        prepared, m, only=BOUNDARY_EDGE_SECTIONS | {"edges", EXCEPTION_SECTION}
    )
    ctx = GuardrailContext(
        app, cfg, loaded, live_imports, datetime.date.today(), m, grants,
        args.approve_weakening, args.expiring_within, state_root=state,
    )  # fmt: skip
    guard = guardrail_findings(ctx)
    changes = [
        *config_changes(state), *guard.findings, *plans, *adr_findings(state, cfg),
        *diff, *budget_guard_findings(state, cfg, m, plan_sha or "HEAD", grants),
    ]  # fmt: skip
    findings = with_fixes([*judged, *changes], m.smell_fixes)
    if args.update:
        save_improved(target, loaded, prepared, m, normalized=normalized)
    effective_mode = "enforce" if guard.force_enforce else cfg.mode
    _emit_check(args, findings, m, effective_mode)
    blocking = effective_mode == "enforce" and any(f.severity == "fail" for f in findings)  # fmt: skip
    missing = _strict_missing(m) if args.strict else ""
    if missing:
        sys.stderr.write(f"strict: sources unavailable: {missing}\n")
    return EXIT_REGRESSION if blocking or missing else EXIT_OK


def _strict_missing(m: Measurement) -> str:
    """Name each fast source that was unavailable or timed out, with its reason."""
    return ", ".join(
        f"{name} ({reason})"
        for name, reason in sorted(m.unavailable.items())
        if name not in m.full_only
    )
