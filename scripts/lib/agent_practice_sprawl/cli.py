"""The ``agent-practice-sprawl`` command: init, check, update, accept, plan-lint, plan-reconcile, test-select, adr-lint, warm and measure."""

from __future__ import annotations

import argparse
import datetime
import json
import os
import stat
import subprocess
import sys
from dataclasses import replace
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as dist_version
from pathlib import Path
from threading import TIMEOUT_MAX
from typing import TYPE_CHECKING, Final, NoReturn, override

from agent_practice_sprawl import audit, doc_sprawl
from agent_practice_sprawl.adrlint import adr_findings, lint_adrs
from agent_practice_sprawl.architecture import warm_symbols
from agent_practice_sprawl.baseline import (
    BASELINE_PATH,
    ID_SEP,
    Baseline,
    BaselineError,
    Entry,
    baseline_text,
    load_baseline,
    parse_baseline,
    prune_edge_rows,
    prune_rows,
    save_baseline,
    write_baseline_bytes,
)
from agent_practice_sprawl.budget_guard import budget_guard_findings
from agent_practice_sprawl.compare import (
    AcceptError,
    Finding,
    accept,
    compare,
    config_changes,
    follow_moves,
    improve,
    judged_prunable_edges,
)
from agent_practice_sprawl.config import (
    BOUNDARY_EDGE_SECTIONS,
    Config,
    ConfigError,
    Target,
    load_config,
    parse_config,
    previous_config_message,
    resolve_target,
)
from agent_practice_sprawl.diffsize import (
    DIFF_NOTE_KEY,
    check_diff,
)
from agent_practice_sprawl.diffsize import (
    scratch_dir as scratch_dir,
)
from agent_practice_sprawl.diffsize import (
    unwind_on_sigterm as unwind_on_sigterm,
)
from agent_practice_sprawl.edgecheck.check import edge_findings
from agent_practice_sprawl.exceptions import SECTION as EXCEPTION_SECTION
from agent_practice_sprawl.exceptions import proposed
from agent_practice_sprawl.excluded import propose_excluded, render_status
from agent_practice_sprawl.files import TEST_GLOBS, listed_files, matches
from agent_practice_sprawl.findings import judged_sections, sort_key
from agent_practice_sprawl.functions import MODULE_SCOPE
from agent_practice_sprawl.gitcalls import Deadline, git_result, run_git
from agent_practice_sprawl.graph import GRAPH_RULE, python_packages
from agent_practice_sprawl.guardrails import (
    AcceptCheck,
    GuardrailContext,
    GuardrailError,
    expiry_approved,
    guardrail_findings,
    parse_approval_grants,
    prepare_accept,
    resolve_expiry,
    split_check_command,
)
from agent_practice_sprawl.guardrails import add_arguments as add_guardrail_arguments
from agent_practice_sprawl.jsonshape import is_list
from agent_practice_sprawl.library_search import search_command as search
from agent_practice_sprawl.lines import count_lines
from agent_practice_sprawl.measure import (
    DEFAULT_BUDGET_S,
    PRUNE_SOURCES,
    measure,
    measurement_to_json,
)
from agent_practice_sprawl.moved_consumers import Traced, trace, with_consumers
from agent_practice_sprawl.moved_edges import edge_importers
from agent_practice_sprawl.moves import (
    MOVES_NOTES,
    OUT_OF_TIME,
    baseline_commit,
    moves_since_baseline,
    snapshot_commit,
)
from agent_practice_sprawl.names import APPROVAL_CONTEXT_ENV, APPROVAL_ROOT_ENV, CONFIG
from agent_practice_sprawl.perf import PERF_SECTION
from agent_practice_sprawl.perf_cli import PerfError, perf_measurement, run_perf
from agent_practice_sprawl.planfit import command as plan_reconcile
from agent_practice_sprawl.planlint import PLAN_NOTE_KEY, branch_base, plan_findings
from agent_practice_sprawl.portfolio import command as portfolio
from agent_practice_sprawl.proposal import (
    PathsError,
    parse_paths,
    propose,
    resolve_roots,
)
from agent_practice_sprawl.renames import SKIPPED_DETAIL
from agent_practice_sprawl.report import (
    info_notes,
    render_json,
    render_runtimes,
    render_text,
    with_fixes,
)
from agent_practice_sprawl.root import SHIM, TOOL_ROOT
from agent_practice_sprawl.rulegen import cli as rules
from agent_practice_sprawl.scaffold import (
    Charter,
    agent_practice_sprawl_toml,
    detected_charters,
    snippets,
    source_files,
    test_file_paths,
)
from agent_practice_sprawl.scope_measure import (
    CAPABILITY_SECTION,
    CONSUMER_SECTION,
    module_id,
)
from agent_practice_sprawl.score_evidence import record_selection
from agent_practice_sprawl.seeding import (
    FIRST_CHARTER,
    record_first_seen,
    seed_baseline,
)
from agent_practice_sprawl.shscan_cli import HELP as SH_SCAN_HELP
from agent_practice_sprawl.shscan_cli import add_arguments as sh_scan_arguments
from agent_practice_sprawl.shscan_cli import cli_main as sh_scan
from agent_practice_sprawl.smells_combine import (
    ASTGREP_SOURCE,
    COMBINED,
    PRESENT_KEY,
    PRODUCERS,
    PYTHON_SOURCE,
)
from agent_practice_sprawl.smells_common import LANGUAGE_SUFFIXES
from agent_practice_sprawl.testmodules import propose_test_modules
from agent_practice_sprawl.testselect import command as test_select
from agent_practice_sprawl.unparsed import (
    UNPARSED_NOTES,
    UNPARSED_PATHS,
    keep_unparsed_after_moves,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agent_practice_sprawl.config import Mode
    from agent_practice_sprawl.proposal import Layout, PathScope
    from agent_practice_sprawl.records import Measurement

EXIT_OK: Final = 0
EXIT_REGRESSION: Final = 1
EXIT_ERROR: Final = 2
COMMIT_STEP: Final = (
    "\nLast, commit agent-practice-sprawl.toml and .agent-practice-sprawl/ before the first check. Config "
    "changes are not reported until they are committed:\n\n"
    "    git add agent-practice-sprawl.toml .agent-practice-sprawl\n"
    "    git commit -m 'Add agent-practice-sprawl limits and baseline'\n"
)
UNREVIEWED: Final = "TODO"
"""``exceptions --propose``'s reason when none is given: too short to load."""
_COGNITIVE: Final = "smell-cognitive-complexity"
_PRUNABLE_SMELLS: Final = {
    _COGNITIVE: {PYTHON_SOURCE, "lizard"},
    "smell-suppression": {ASTGREP_SOURCE, "astgrep", "lizard"},
}


class CliError(Exception):
    """A usage or setup problem; ``main`` prints it as one line and exits 2."""


class _Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> NoReturn:
        sys.stderr.write(f"agent-practice-sprawl: error: {message}\n")
        raise SystemExit(EXIT_ERROR)


def package_version() -> str:
    """Return the installed distribution version, else the checkout VERSION file."""
    try:
        return dist_version("agent-practice-sprawl")
    except PackageNotFoundError:
        path = TOOL_ROOT / "VERSION"
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise CliError(f"cannot read {path}") from exc
        if not text:
            raise CliError(f"{path} is empty") from None
        return text


def _budget_seconds(value: str) -> float:
    seconds = float(value)
    if not 0 < seconds < TIMEOUT_MAX:
        raise argparse.ArgumentTypeError(
            f"expected seconds between 0 and {TIMEOUT_MAX}"
        )
    return seconds


def _build_parser() -> argparse.ArgumentParser:
    common = _Parser(add_help=False)
    common.add_argument("--root", type=Path, default=None, help="repo root (default: current folder)")  # fmt: skip
    common.add_argument("--sidecar", type=Path, default=None, help="sidecar dir for config and state")  # fmt: skip
    parser = _Parser(prog="agent-practice-sprawl", description="Ratchet repo growth.")
    parser.add_argument("--version", action="version", version=f"agent-practice-sprawl {package_version()}")  # fmt: skip
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)

    def cmd(name: str, help_text: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, parents=[common], help=help_text)

    init = cmd("init", "write agent-practice-sprawl.toml and a baseline")
    init.add_argument("--paths", nargs="+", default=[], metavar="GLOB", help="measure only these folders, such as 'plugins/x/**' (default: all)")  # fmt: skip
    check = cmd("check", "compare with the baseline (read-only by default)")
    check.add_argument("--format", choices=("text", "json"), default="text")
    update_group = check.add_mutually_exclusive_group()
    update_group.add_argument(
        "--update",
        action="store_true",
        help="tighten and seed .agent-practice-sprawl/baseline.json in place",
    )
    update_group.add_argument(
        "--no-update",
        action="store_true",
        help="read-only check (default; kept for compatibility)",
    )
    check.add_argument("--full", action="store_true", help="also run full sources")
    check.add_argument(
        "--budget-seconds",
        type=_budget_seconds,
        default=DEFAULT_BUDGET_S,
        help=f"shared measurement budget in seconds (default: {DEFAULT_BUDGET_S:g})",
    )
    check.add_argument("--strict", action="store_true", help="exit 1 when a fast source is unavailable or timed out, in any mode")  # fmt: skip
    check.add_argument("--all-warnings", action="store_true", help="show every WARN")
    check.add_argument("--verbose", action="store_true", help="show every WARN and source runtimes")  # fmt: skip
    status = cmd("status", "show resolved app/sidecar roots, config mode and baseline")
    status.add_argument("--format", choices=("text", "json"), default="text")
    audit_cmd = cmd(
        "audit", "audit repo against per-language base standards (read-only)"
    )
    audit_cmd.add_argument("--format", choices=("text", "json"), default="text")
    audit_cmd.add_argument(
        "--top", type=int, default=10, help="maximum hotspots/findings to display"
    )
    cmd("update", "tighten the baseline only")
    prune = cmd("prune-edges", "remove stale baseline import edges only")
    prune.add_argument(
        "--dry-run", action="store_true", help="list exact rows without writing"
    )
    prune_accepted = cmd("prune-accepted", "remove stale accepted smell rows")
    prune_accepted.add_argument(
        "--section", action="append", choices=tuple(_PRUNABLE_SMELLS), required=True
    )
    prune_accepted.add_argument(
        "--dry-run", action="store_true", help="list exact rows without writing"
    )
    acc = cmd("accept", "accept measured regressions")
    acc.add_argument("section")
    acc.add_argument("identities", nargs="*", metavar="identity", help="omit for every new exception")  # fmt: skip
    acc.add_argument("--reason", required=True)
    lint = cmd("plan-lint", "lint changed plans for a budget")
    lint.add_argument("--all", action="store_true", help="lint every plan, not only changed ones")  # fmt: skip
    plan_reconcile.add_arguments(
        sub.add_parser("plan-reconcile", help=plan_reconcile.HELP)
    )
    test_select.add_arguments(
        sub.add_parser("test-select", parents=[common], help=test_select.HELP)
    )
    cmd("adr-lint", "lint decision records in docs/adr")
    cmd("warm", "download the tree-sitter grammars once")
    perf = cmd("perf", "run the [[perf]] budgets and ratchet them")
    perf.add_argument("--name", help="run only this budget")
    perf.add_argument("--no-update", action="store_true")
    exc = cmd("exceptions", "list or propose [[exception]] entries")
    exc.add_argument("--propose", action="store_true", help="print one for each new crossing import")  # fmt: skip
    exc.add_argument("--reason", default=UNREVIEWED, help="the reason to print")
    split = cmd("split-check", "verify module splits")
    add_guardrail_arguments(sub, check, acc, exc, split)
    meas = cmd("measure", "print a measurement")
    meas.add_argument(
        "--budget-seconds", type=_budget_seconds, default=DEFAULT_BUDGET_S
    )
    meas.add_argument("--json", action="store_true", help="the only format")
    portfolio.add_arguments(sub.add_parser("portfolio", help=portfolio.HELP))
    search.add_arguments(sub.add_parser("library-search", help=search.HELP))
    sh_scan_arguments(cmd("sh-scan", SH_SCAN_HELP))
    docs = cmd("doc-sprawl", "preview Markdown inventory and cleanup candidates")
    docs.add_argument("--agent-practice-docs", action="store_true", help="run the configured documentation tool's JSON cleanup dry-run")  # fmt: skip
    rules.add_arguments(sub.add_parser("rules", help=rules.HELP))
    return parser


def _target(args: argparse.Namespace, *, allow_missing_sidecar: bool = False) -> Target:
    return resolve_target(
        args.root, args.sidecar, allow_missing_sidecar=allow_missing_sidecar
    )


def _load(root: Path) -> Config:
    if (message := previous_config_message(root)) is not None:
        raise CliError(message)
    if not (root / CONFIG).is_file():
        raise CliError(f"no agent-practice-sprawl.toml in {root}; run {SHIM} init")
    return load_config(root)


def _judged_baseline(m: Measurement) -> Baseline:
    """Baseline of every section whose source ran and succeeded."""
    failed = {s for n in m.unavailable for s in m.sections_by_source.get(n, [])}
    ran = {s for owned in m.sections_by_source.values() for s in owned} - failed
    return Baseline(
        sections={
            s: {ident: Entry(value) for ident, value in m.counts.get(s, {}).items()}
            for s in sorted(ran)
        },
        graph_rule=GRAPH_RULE,
    )


def _without_charters(b: Baseline, charters: Mapping[str, Charter]) -> Baseline:
    """Drop capability and consumer entries that a charter now lists."""
    listed = {
        CAPABILITY_SECTION: {
            module_id(name, c) for name, ch in charters.items() for c in ch.capabilities
        },
        CONSUMER_SECTION: {
            module_id(name, c) for name, ch in charters.items() for c in ch.consumers
        },
    }
    return replace(
        b,
        sections={
            section: {
                ident: entry
                for ident, entry in ids.items()
                if ident not in listed.get(section, set())
            }
            for section, ids in b.sections.items()
        },
    )


def _prepared(
    root: Path,
    loaded: Baseline,
    m: Measurement,
    cfg: Config,
    *,
    state_root: Path | None = None,
    saved: bool = True,
) -> tuple[Baseline, list[Finding], bool]:
    """Follow moves since the baseline's commit, seed unjudged sections and new
    modules, then record first sightings."""
    deadline = Deadline()
    moves = moves_since_baseline(
        root,
        cfg,
        identity_origin=loaded.identity_origin,
        deadline=deadline,
        state_root=state_root,
    )
    traced = trace(root, moves, cfg, edge_importers(m.extra), deadline)
    notes = list(moves.notes)
    if deadline.ran_out and OUT_OF_TIME not in notes:
        traced = Traced({}, {})
        notes.append(OUT_OF_TIME)
    if notes:
        m.extra[MOVES_NOTES] = notes
    moved = follow_moves(loaded, m, moves.renames, traced=traced.edges)
    moved = with_consumers(moved, traced.consumers, moves.before)
    keep_unparsed_after_moves(m, moved, cfg)
    seeded, findings = seed_baseline(moved, m, cfg)
    findings = [_unsaved_reseed(f, saved=saved) for f in findings]
    if moves.skipped:
        findings.append(Finding("moves", "renames", SKIPPED_DETAIL, "warn"))
    traced_sections = {s for s in ("edges", CONSUMER_SECTION) if loaded.sections.get(s)}
    normalized = (
        not notes
        and not moves.skipped
        and (moves.commit != "HEAD" or loaded.identity_origin is None)
        and traced_sections <= judged_sections(m)
    )
    return record_first_seen(seeded, m, datetime.date.today()), findings, normalized


def _save_partial(
    state_root: Path, baseline: Baseline, *, app_root: Path | None = None
) -> None:
    """Keep the snapshot of identities this write did not revisit."""
    is_sidecar = app_root is not None and app_root.resolve() != state_root.resolve()
    origin = baseline.identity_origin or (
        snapshot_commit(app_root) if is_sidecar and app_root else baseline_commit(state_root)
    )  # fmt: skip
    save_baseline(state_root, replace(baseline, identity_origin=origin))


def _save_improved(
    app_root: Path,
    state_root: Path,
    loaded: Baseline,
    prepared: Baseline,
    m: Measurement,
    *,
    normalized: bool,
) -> None:
    """Improve the prepared baseline and save it when it differs from ``loaded``."""
    new = improve(prepared, m)
    if baseline_text(new) == baseline_text(loaded):
        return
    is_sidecar = app_root.resolve() != state_root.resolve()
    if normalized:
        origin = (
            snapshot_commit(app_root)
            if is_sidecar or loaded.identity_origin or baseline_commit(state_root)
            else None
        )
        save_baseline(state_root, replace(new, identity_origin=origin))
    else:
        _save_partial(state_root, new, app_root=app_root)


def approval_context_for(root: Path, state_root: Path | None = None) -> str:
    """Return inherited grant text applicable to the target checkout."""
    context = os.environ.get(APPROVAL_CONTEXT_ENV, "")
    scope = os.environ.get(APPROVAL_ROOT_ENV)
    allowed = {root.resolve(), state_root.resolve()} if state_root else {root.resolve()}
    if context and scope is not None and (not scope or Path(scope).resolve() not in allowed):  # fmt: skip
        return ""
    return context


def _approval_context(root: Path, state_root: Path | None = None) -> dict[str, str]:
    from agent_practice_sprawl.guardrails.exact import validated

    lines = approval_context_for(root, state_root).splitlines()
    grants: list[str] = []
    for line in lines:
        if line.startswith("exact:"):
            if os.environ.get(APPROVAL_ROOT_ENV) and (
                key := validated(line, root, state_root or root)
            ):
                grants.append(key)
        else:
            grants.append(line)
    return parse_approval_grants("\n".join(grants))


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


def _status(args: argparse.Namespace) -> int:
    target = _target(args)
    cfg, loaded = _load(target.state_root), load_baseline(target.state_root)
    sys.stdout.write(render_status(target, cfg, loaded, args.format) + "\n")
    return EXIT_OK


def _measure_target(
    app: Path,
    state: Path,
    cfg: Config,
    *,
    full: bool = False,
    baseline: Baseline | None = None,
    budget_s: float = DEFAULT_BUDGET_S,
) -> Measurement:
    return measure(
        app,
        cfg,
        full=full,
        baseline=baseline,
        budget_s=budget_s,
        state_root=state if state != app else None,
    )


def _check(args: argparse.Namespace) -> int:
    target = _target(args)
    app, state = target.app_root, target.state_root
    grants = _approval_context(app, state)
    cfg, loaded = _load(state), load_baseline(state)
    m = _measure_target(
        app, state, cfg, full=args.full, baseline=loaded, budget_s=args.budget_seconds
    )
    prepared, seeded, normalized = _prepared(
        app, loaded, m, cfg, state_root=state, saved=args.update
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
        _save_improved(app, state, loaded, prepared, m, normalized=normalized)
    effective_mode = "enforce" if guard.force_enforce else cfg.mode
    _emit_check(args, findings, m, effective_mode)
    blocking = effective_mode == "enforce" and any(f.severity == "fail" for f in findings)  # fmt: skip
    missing = _strict_missing(m) if args.strict else ""
    if missing:
        sys.stderr.write(f"strict: sources unavailable: {missing}\n")
    return EXIT_REGRESSION if blocking or missing else EXIT_OK


def _unsaved_reseed(f: Finding, *, saved: bool) -> Finding:
    """Fail a first-charter re-seed that a read-only check would never save.

    Otherwise every gate run would re-seed in memory and accept new crossings.
    """
    if saved or f.kind != "baseline" or not f.detail.startswith(FIRST_CHARTER):
        return f
    detail = f"{f.detail}; not saved: run update or check --update to record it"
    return replace(f, detail=detail, severity="fail")


def _strict_missing(m: Measurement) -> str:
    """Name each fast source that was unavailable or timed out, with its reason."""
    return ", ".join(
        f"{name} ({reason})"
        for name, reason in sorted(m.unavailable.items())
        if name not in m.full_only
    )


def _update(args: argparse.Namespace) -> int:
    target = _target(args)
    app, state = target.app_root, target.state_root
    cfg, loaded = _load(state), load_baseline(state)
    m = _measure_target(app, state, cfg, baseline=loaded)
    prepared, seeded, normalized = _prepared(app, loaded, m, cfg, state_root=state)
    _save_improved(app, state, loaded, prepared, m, normalized=normalized)
    sys.stdout.writelines(f"{f.kind} {f.identity}: {f.detail}\n" for f in seeded)
    sys.stdout.write("baseline tightened\n")
    return EXIT_OK


def _require_current_identities(
    target: Target, cfg: Config, loaded: Baseline, m: Measurement
) -> None:
    deadline = Deadline()
    moves = moves_since_baseline(
        target.app_root,
        cfg,
        identity_origin=loaded.identity_origin,
        deadline=deadline,
        state_root=target.state_root,
    )
    if moves.notes:
        raise CliError(
            f"cannot verify baseline identity history: {' '.join(moves.notes)}"
        )
    if (
        moves.skipped
        or moves.commit == "HEAD"
        or (
            loaded.identity_origin is not None
            and moves.commit != loaded.identity_origin
        )
    ):
        raise CliError("cannot verify baseline identity history for edge prune")
    traced = trace(target.app_root, moves, cfg, edge_importers(m.extra), deadline)
    moved = follow_moves(loaded, m, moves.renames, traced=traced.edges)
    moved = with_consumers(moved, traced.consumers, moves.before)
    # Name-based carry-over still runs after committing the splice. Only
    # history-dependent changes would be lost by re-anchoring the baseline.
    without_history = follow_moves(loaded, m, {})
    if (
        deadline.ran_out
        or moved != without_history
        or moved.sections.get("edges") != loaded.sections.get("edges")
    ):
        raise CliError("edge prune requires a baseline without pending identity moves")


def _prune_edges(args: argparse.Namespace) -> int:
    target = _target(args)
    app, state = target.app_root, target.state_root
    path = state / BASELINE_PATH
    if path.is_symlink():
        raise CliError("edge prune requires a regular baseline file")
    original = path.read_bytes()
    try:
        text = original.decode("utf-8")
    except UnicodeDecodeError as error:
        raise BaselineError("baseline must be UTF-8") from error
    loaded = parse_baseline(text)
    held = loaded.sections.get("edges", {})
    if not held:
        prune_edge_rows(text, {})
        return EXIT_OK
    if loaded.graph_rule != GRAPH_RULE:
        raise CliError("edge prune requires a baseline with the current graph rule")
    snapshot = snapshot_commit(app)
    if snapshot is None:
        raise CliError("edge prune requires a clean app checkout")
    config_path = state / CONFIG
    config_bytes = config_path.read_bytes()
    cfg = _load(state)
    m = measure(app, cfg, baseline=loaded, registry=PRUNE_SOURCES, state_root=state)
    live = judged_prunable_edges(m, held)
    candidate, removed = prune_edge_rows(text, live)
    if removed:
        _require_current_identities(target, cfg, loaded, m)
        if snapshot_commit(app) != snapshot or config_path.read_bytes() != config_bytes:
            raise CliError("app checkout or config changed during edge prune")
        if args.dry_run:
            if path.read_bytes() != original:
                raise CliError("baseline changed during edge prune")
        else:
            write_baseline_bytes(path, candidate.encode("utf-8"), expected=original)
    sys.stdout.writelines(f"{row}\n" for row in removed)
    return EXIT_OK


def _prune_smell_rows(
    loaded: Baseline, m: Measurement, sections: set[str]
) -> dict[str, set[str]]:
    combined = set(m.sections_by_source.get(COMBINED, ()))
    required = {source for section in sections for source in _PRUNABLE_SMELLS[section]}
    if (
        not sections <= combined & judged_sections(m) & m.counts.keys()
        or not required <= m.sections_by_source.keys() - m.unavailable.keys()
    ):
        raise CliError("prune-accepted requires a complete combined smell measurement")
    if m.extra.get(UNPARSED_PATHS) or m.extra.get(UNPARSED_NOTES):
        raise CliError("prune-accepted found unparsed paths")
    return {
        section: {
            ident
            for ident, entry in loaded.sections.get(section, {}).items()
            if entry.accepted is not None and ident not in m.counts[section]
        }
        for section in sorted(sections)
    }


def _prune_smell_paths(
    app: Path, cfg: Config, m: Measurement, stale: Mapping[str, set[str]]
) -> set[str]:
    raw = m.extra.get(PRESENT_KEY)
    present: set[str] = (
        {item for item in raw if isinstance(item, str)} if is_list(raw) else set()
    )
    overloaded = {
        ident.partition("#")[0] for ident in m.function_metrics if "#" in ident
    }
    stable = present - overloaded
    app = app.resolve()
    paths: set[str] = set()
    for section, ids in stale.items():
        for ident in sorted(ids):
            if ident not in stable or "#" in ident:
                raise CliError(
                    f"cannot verify stable measured place: {section}/{ident}"
                )
            paths.add(_verified_smell_path(app, cfg, section, ident))
    return paths


def _verified_smell_path(app: Path, cfg: Config, section: str, ident: str) -> str:
    path, _, place = ident.partition(ID_SEP)
    source = app / path
    regular = source.is_file() and source.resolve() == source
    if not place or not source.is_relative_to(app) or not regular:
        raise CliError(f"cannot verify stable measured place: {section}/{ident}")
    if matches(path, (*cfg.generated, *cfg.vendor)) or not _covered_smell_place(
        cfg, section, path, place
    ):
        raise CliError(f"place is outside measured smell scope: {section}/{ident}")
    return path


def _covered_smell_place(cfg: Config, section: str, path: str, place: str) -> bool:
    suffix = Path(path).suffix
    if section == _COGNITIVE:
        return suffix == ".py" and place != MODULE_SCOPE
    return not matches(path, cfg.tests) and any(
        suffix in values for values in LANGUAGE_SUFFIXES.values()
    )


def _require_smell_history(
    target: Target,
    cfg: Config,
    loaded: Baseline,
    m: Measurement,
    stale: Mapping[str, set[str]],
    snapshot: str,
) -> None:
    app = target.app_root
    deadline = Deadline()
    moves = moves_since_baseline(
        app,
        cfg,
        identity_origin=loaded.identity_origin,
        deadline=deadline,
        state_root=target.state_root,
    )
    if (
        moves.notes
        or moves.skipped
        or moves.commit == "HEAD"
        or loaded.identity_origin not in {None, moves.commit}
        or run_git(
            app,
            "merge-base",
            "--is-ancestor",
            moves.commit,
            snapshot,
            deadline=deadline,
        )
        is None
    ):
        raise CliError("cannot verify baseline identity history for prune-accepted")
    moved = follow_moves(loaded, m, moves.renames)
    if any(
        moved.sections.get(section) != loaded.sections.get(section) for section in stale
    ):
        raise CliError(
            "prune-accepted requires selected sections without pending identity moves"
        )
    for section, ids in stale.items():
        smell = section.removeprefix("smell-")
        if ids and moves.before.smells.get(smell) != cfg.smells.get(smell):
            raise CliError(
                f"smell settings changed since baseline identity origin: {section}"
            )
    paths = _prune_smell_paths(app, cfg, m, stale)
    changed = run_git(
        app,
        "diff",
        "--no-renames",
        "--diff-filter=ADT",
        "--name-only",
        "-z",
        moves.commit,
        snapshot,
        "--",
        *sorted(paths),
        deadline=deadline,
    )
    if changed != b"":
        raise CliError("cannot verify stable baseline paths for prune-accepted")


def _prune_input(path: Path) -> tuple[bytes, str]:
    if not stat.S_ISREG(path.lstat().st_mode):
        raise CliError(f"prune-accepted requires a regular file: {path}")
    content = path.read_bytes()
    try:
        return content, content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CliError(f"prune-accepted requires UTF-8: {path}") from error


def _prune_accepted(args: argparse.Namespace) -> int:
    target = _target(args)
    app, state = target.app_root, target.state_root
    path, config_path = state / BASELINE_PATH, state / CONFIG
    if path.parent.is_symlink():
        raise CliError("prune-accepted requires a regular state directory")
    original, text = _prune_input(path)
    config_bytes, config_text = _prune_input(config_path)
    cfg = parse_config(config_text)
    loaded = parse_baseline(text)
    snapshot = snapshot_commit(app)
    if snapshot is None:
        raise CliError("prune-accepted requires a clean app checkout")
    m = _measure_target(app, state, cfg, baseline=loaded)
    stale = _prune_smell_rows(loaded, m, set(args.section))
    candidate, removed = prune_rows(text, stale)
    if removed:
        _require_smell_history(target, cfg, loaded, m, stale, snapshot)

    def validate() -> None:
        if (
            snapshot_commit(app) != snapshot
            or not stat.S_ISREG(config_path.lstat().st_mode)
            or config_path.read_bytes() != config_bytes
        ):
            raise CliError("app checkout or config changed during prune-accepted")
        if path.parent.is_symlink() or not stat.S_ISREG(path.lstat().st_mode):
            raise CliError("baseline path changed during prune-accepted")

    if removed and not args.dry_run:
        write_baseline_bytes(
            path, candidate.encode("utf-8"), expected=original, validate=validate
        )
    else:
        validate()
        if path.read_bytes() != original:
            raise CliError("baseline changed during prune-accepted")
    sys.stdout.writelines(f"{row}\n" for row in removed)
    return EXIT_OK


def _accept(args: argparse.Namespace) -> int:
    target = _target(args)
    app, state = target.app_root, target.state_root
    grants = _approval_context(app, state)
    cfg, loaded = _load(state), load_baseline(state)
    section: str = args.section
    identities: list[str] = args.identities
    if section == "module-budget":
        raise CliError(
            "module-budget comes from [[module]].budget_lines in agent-practice-sprawl.toml; "
            "simplify the change or review and raise that module's configured budget with the "
            "accountable overseer. Rerun agent-practice-sprawl check --no-update. See the "
            "Sprawl checkout's docs/configuration.md#module-budgets-and-ceilings"
        )
    if section == "module-weight":
        raise CliError(
            "module-weight cannot be accepted; split the module or reduce its "
            "decisions/lines, and rerun agent-practice-sprawl check --no-update"
        )
    if section == "hard-limit":
        raise GuardrailError("hard-limit findings are un-overridable ceilings and cannot be accepted")  # fmt: skip
    if not identities and section != EXCEPTION_SECTION:
        raise CliError(f"accept {section} needs an identity")
    m = (
        perf_measurement(app, cfg, identities)
        if section == PERF_SECTION
        else _measure_target(app, state, cfg, full=True, baseline=loaded)
    )
    today = datetime.date.today()
    req = AcceptCheck(
        section, identities, (), args.allow_batch, args.expires, today,
        root=app, state_root=state,
    )  # fmt: skip
    expires = prepare_accept(cfg, loaded, m, req, grants)
    new = accept(loaded, m, section, identities or None, args.reason, today, expires=expires)  # fmt: skip
    _save_partial(state, new, app_root=app)
    before = loaded.sections.get(section, {})
    for ident, entry in sorted(new.sections[section].items()):
        if before.get(ident) != entry:
            exp = f"expires {entry.expires}, " if entry.expires else ""
            sys.stdout.write(f"accepted {section} {ident}: value {entry.value}, {entry.accepted}, {exp}reason: {entry.reason}\n")  # fmt: skip
    return EXIT_OK


def _perf(args: argparse.Namespace) -> int:
    target = _target(args)
    app, state = target.app_root, target.state_root
    return run_perf(
        app, _load(state), args.name, update=not args.no_update,
        save=lambda r, b: _save_partial(r, b, app_root=app), state_root=state,
    )  # fmt: skip


def _plan_lint(args: argparse.Namespace) -> int:
    target = _target(args)
    app, state = target.app_root, target.state_root
    grants, cfg = _approval_context(app, state), _load(state)
    base = None if args.all else branch_base(state, cfg)
    findings, note = plan_findings(state, cfg, base, grants, app)
    if note is not None:
        sys.stderr.write(note + "\n")
    for finding in findings:
        label = "" if finding.severity == "fail" else "warning: "
        sys.stdout.write(f"{finding.identity}: {label}{finding.detail}\n")
    return EXIT_REGRESSION if any(f.severity == "fail" for f in findings) else EXIT_OK


def _adr_lint(args: argparse.Namespace) -> int:
    state = _target(args).state_root
    lines = lint_adrs(state, _load(state))
    sys.stdout.writelines(f"{line}\n" for line in lines)
    return EXIT_REGRESSION if lines else EXIT_OK


def _warm(args: argparse.Namespace) -> int:
    """Cache the grammars, so later checks need no network."""
    result = warm_symbols(_target(args).app_root)
    if not result.ok:
        raise CliError(f"warm failed: {result.error}")
    sys.stdout.write(result.stdout)
    return EXIT_OK


def _exceptions(args: argparse.Namespace) -> int:
    """List the exceptions, or print TOML for the new edges to review (decision 53)."""
    target = _target(args)
    app, state = target.app_root, target.state_root
    cfg = _load(state)
    propose: bool = args.propose
    reason: str = args.reason
    if not propose:
        for item in cfg.exceptions:
            exp = f" (expires {item.expires.isoformat()})" if item.expires else ""
            sys.stdout.write(f"{item.since.isoformat()}{exp} {item.edge}: {item.reason}\n")  # fmt: skip
        return EXIT_OK
    loaded = load_baseline(state)
    m = _measure_target(app, state, cfg, baseline=loaded)
    if "edges" not in judged_sections(m):
        why = m.unavailable.get("graph", "not judged")
        raise CliError(f"the import graph did not run: {why}")
    prepared, _seeded, _normalized = _prepared(app, loaded, m, cfg, state_root=state)
    new = sorted(f.identity for f in compare(m, prepared, cfg) if f.kind == "edges")
    today = datetime.date.today()
    ok = expiry_approved(app, cfg, loaded, _approval_context(app, state), state_root=state)  # fmt: skip
    expires = resolve_expiry(cfg, today, args.expires, approved=ok)
    sys.stdout.write(proposed(new, reason, today, expires))
    return EXIT_OK


def _measure(args: argparse.Namespace) -> int:
    target = _target(args)
    m = _measure_target(
        target.app_root,
        target.state_root,
        _load(target.state_root),
        budget_s=args.budget_seconds,
    )
    sys.stdout.write(json.dumps(measurement_to_json(m), indent=2, sort_keys=True) + "\n")  # fmt: skip
    return EXIT_OK


def _scoped(root: Path, given: Sequence[str]) -> tuple[PathScope, list[str]]:
    """Return the ``--paths`` scope and the listed files inside it."""
    try:
        scope = parse_paths(root, given)
        listed = [path for path in listed_files(root) if scope.contains(path)]
        scope = resolve_roots(scope, listed)
    except PathsError as error:
        raise CliError(str(error)) from error
    tests = scope.test_globs(TEST_GLOBS)
    for glob in scope.globs() if scope.prefixes else ():
        if not source_files([p for p in listed if matches(p, (glob,))], tests):
            raise CliError(f"--paths {glob} holds no source files")
    return scope, listed


def _layout(root: Path, scope: PathScope, listed: Sequence[str]) -> Layout:
    tests = scope.test_globs(TEST_GLOBS)
    excluded = propose_excluded(listed)
    paths = source_files(
        listed, tests, (*excluded.generated, *excluded.vendor), scope.globs()
    )
    held = python_packages(root, paths).held
    layout = propose(paths, scope, held, tests)
    return replace(layout, generated=excluded.generated, vendor=excluded.vendor)


def _init(args: argparse.Namespace) -> int:
    target = _target(args, allow_missing_sidecar=True)
    root, state = target.app_root, target.state_root
    if (message := previous_config_message(state)) is not None:
        raise CliError(message)
    if (found := state / CONFIG).exists():
        raise CliError(f"{found.name} already exists in {state}; init will not overwrite")  # fmt: skip
    scope, listed = _scoped(root, args.paths)
    layout = _layout(root, scope, listed)
    tests = test_file_paths(listed, layout.tests)
    test_lines = count_lines(root, tests)
    layout = replace(layout, test_modules=propose_test_modules(layout.modules, tests))
    lines = count_lines(root, [p for m in layout.modules for p in m.files])
    lines.update(count_lines(root, layout.unassigned))
    today = datetime.date.today()
    text = agent_practice_sprawl_toml(layout, lines, today, test_lines)
    draft = parse_config(text)
    m = _measure_target(root, state, draft, full=True)
    missing = sorted(
        n for n in m.unavailable
        if (m.sections_by_source.get(n) or n in PRODUCERS) and n not in m.full_only
    )  # fmt: skip
    later = sorted(n for n in m.unavailable if n in m.full_only)
    names = [module.name for module in draft.modules]
    charters, dropped = detected_charters(m.counts, names)
    text = agent_practice_sprawl_toml(layout, lines, today, test_lines, charters)
    parse_config(text)
    judged = record_first_seen(_judged_baseline(m), m, today)
    if target.sidecar is not None:
        state.mkdir(parents=True, exist_ok=True)
        judged = replace(judged, identity_origin=snapshot_commit(root))
    save_baseline(state, _without_charters(judged, charters))
    (state / CONFIG).write_text(text, encoding="utf-8")
    skipped = f"consumers left out of charters (no such module): {', '.join(dropped)}\n" if dropped else ""  # fmt: skip
    sys.stdout.write(
        "wrote agent-practice-sprawl.toml and .agent-practice-sprawl/baseline.json in observe mode\n"
        f"unavailable sources: {', '.join(sorted(m.unavailable)) or 'none'}\n"
        "each module's charter lists what init detected; write its owns line\n"
        f"{skipped}{_init_notes(m, missing, later, layout)}\n"
        + snippets("agent-practice-sprawl")
        + COMMIT_STEP
    )
    return EXIT_OK


def _init_notes(
    m: Measurement, missing: Sequence[str], later: Sequence[str], layout: Layout
) -> str:
    """Notes on sections init left out: skipped, or from a source that did not run."""
    lines = [f"note: {note}" for note in info_notes(m)]
    if proposed := [*layout.generated, *layout.vendor]:
        lines.append(f"note: proposed generated/vendor globs: {', '.join(proposed)}")
    lines += [
        f"note: source {name} ({m.unavailable[name]}) was not seeded; "
        "the first check that can run it seeds its sections"
        for name in missing
    ]
    lines += [
        f"note: full source {name} ({m.unavailable[name]}) left out; "
        "the first check --full seeds its section"
        for name in later
    ]
    lines.append(
        "note: run 'agent-practice-sprawl audit' (read-only) to review "
        "per-language base standards and integration-point complexity"
    )
    return "".join(f"{line}\n" for line in lines)


def _sh_scan(args: argparse.Namespace) -> int:
    args.root = _target(args).app_root
    return sh_scan(args)


def _git_stdout(root: Path, args: list[str], deadline: Deadline, what: str) -> str:
    """Stdout of one git call in ``root``, or a ``CliError`` when it fails."""
    done = git_result(root, args, deadline)
    if done is None:
        raise CliError(f"test-select: git {what} failed")
    if done.returncode != 0:
        detail = done.stderr.decode("utf-8", "replace").strip()
        raise CliError(
            f"test-select: {detail or f'git {what} exited {done.returncode}'}"
        )
    return done.stdout.decode("utf-8", "replace")


def _diff_names(root: Path, base: str) -> tuple[str, ...]:
    """Paths ``git diff --name-only <base>`` lists against the working tree.

    The revision is peeled to a commit first. Inherited ``GIT_DIR`` and the
    other repository-selecting variables are dropped by ``git_result``.
    """
    deadline = Deadline(30)
    sha = _git_stdout(
        root,
        ["rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}"],
        deadline,
        "rev-parse",
    ).strip()
    diff = _git_stdout(
        root,
        [
            "diff",
            "-z",
            "--no-renames",
            "--name-only",
            "--relative",
            "--end-of-options",
            sha,
            "--",
            ".",
        ],
        deadline,
        "diff",
    )
    new = _git_stdout(
        root,
        ["ls-files", "-z", "--others", "--exclude-standard", "--", "."],
        deadline,
        "ls-files",
    )
    return tuple(line for line in (diff + new).split("\0") if line)


def _test_select(args: argparse.Namespace) -> int:
    """Print test globs for changes since ``--base``, or ``full`` with a reason."""
    target = _target(args)
    base: str = args.base
    style: str = args.format
    root = target.app_root
    cfg = _load(target.state_root)
    paths = _diff_names(root, base)
    if target.state_root != root:
        paths = (*paths, CONFIG)
    listed = ["ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "."]
    inventory = _git_stdout(root, listed, Deadline(30), "ls-files").split("\0")
    if style != "pytest":
        sys.stdout.write(
            test_select.render(cfg, paths, style, root=root, inventory=inventory)
        )
    else:
        files, reason = test_select.pytest_files(root, cfg, paths, inventory)
        if not files:
            print(f"test-select: full suite: {reason}", file=sys.stderr)
        else:
            print("\n".join(files))
        if args.record_selection and files != [test_select.NOTHING]:
            record_selection(root, bool(files))
    return EXIT_OK


def _audit(args: argparse.Namespace) -> int:
    target = _target(args)
    cfg = _load(target.state_root)
    report = audit.run_audit(target.app_root, cfg, top=args.top)
    if args.format == "json":
        sys.stdout.write(json.dumps(audit.audit_to_dict(report), indent=2) + "\n")
    else:
        sys.stdout.write(audit.format_audit_text(report, top=args.top))
    return EXIT_OK


_COMMANDS: Final = {
    "init": _init,
    "check": _check,
    "audit": _audit,
    "status": _status,
    "update": _update,
    "prune-edges": _prune_edges,
    "prune-accepted": _prune_accepted,
    "accept": _accept,
    "plan-lint": _plan_lint,
    "plan-reconcile": plan_reconcile.cli_main,
    "test-select": _test_select,
    "adr-lint": _adr_lint,
    "measure": _measure,
    "exceptions": _exceptions,
    "perf": _perf,
    "warm": _warm,
    "portfolio": portfolio.cli_main,
    "library-search": search.cli_main,
    "sh-scan": _sh_scan,
    "rules": rules.cli_main,
    "doc-sprawl": doc_sprawl.cli_main,
    "split-check": split_check_command,
}


_CLI_ERRORS: Final = (
    CliError,
    PerfError,
    ConfigError,
    AcceptError,
    BaselineError,
    GuardrailError,
    subprocess.CalledProcessError,
    OSError,
)


def main(argv: Sequence[str] | None = None) -> int:
    """Run a command. Exit codes: 0 pass, 1 enforced regression, 2 error.

    Delegated previews preserve the documentation tool's exit status.
    """
    try:
        args = _build_parser().parse_args(None if argv is None else list(argv))
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else EXIT_ERROR
    except (CliError, OSError) as error:
        sys.stderr.write(
            f"agent-practice-sprawl: error: {' '.join(str(error).split())}\n"
        )
        return EXIT_ERROR
    try:
        return (_COMMANDS.get(args.command) or args.run)(args)
    except _CLI_ERRORS as error:
        sys.stderr.write(
            f"agent-practice-sprawl: error: {' '.join(str(error).split())}\n"
        )
        return EXIT_ERROR
