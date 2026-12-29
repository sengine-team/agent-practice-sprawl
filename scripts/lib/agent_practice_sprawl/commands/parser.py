"""The command line: every command and its options."""

from __future__ import annotations

import argparse
import sys
from importlib.metadata import PackageNotFoundError, version as dist_version
from pathlib import Path
from threading import TIMEOUT_MAX
from typing import Final, NoReturn, override

from agent_practice_sprawl.checks import DEFAULT_BUDGET_S
from agent_practice_sprawl.commands.common import EXIT_ERROR, CliError
from agent_practice_sprawl.commands.prune_accepted import PRUNABLE_SMELLS
from agent_practice_sprawl.guardrails import add_arguments as add_guardrail_arguments
from agent_practice_sprawl.library_search import search_command as search
from agent_practice_sprawl.planfit import command as plan_reconcile
from agent_practice_sprawl.portfolio import command as portfolio
from agent_practice_sprawl.root import TOOL_ROOT
from agent_practice_sprawl.rulegen import cli as rules
from agent_practice_sprawl.shscan_cli import (
    HELP as SH_SCAN_HELP,
    add_arguments as sh_scan_arguments,
)
from agent_practice_sprawl.testselect import command as test_select

UNREVIEWED: Final = "TODO"
"""``exceptions --propose``'s reason when none is given: too short to load."""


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


def build_parser() -> argparse.ArgumentParser:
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
        "--section", action="append", choices=tuple(PRUNABLE_SMELLS), required=True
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
