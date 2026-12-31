"""The command line: every command and its options."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from threading import TIMEOUT_MAX
from typing import TYPE_CHECKING, Final, NoReturn, Protocol, override

from agent_practice_sprawl.commands.common import EXIT_ERROR, CliError
from agent_practice_sprawl.root import TOOL_ROOT

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

UNREVIEWED: Final = "TODO"
"""``exceptions --propose``'s reason when none is given: too short to load."""


class _Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> NoReturn:
        sys.stderr.write(f"agent-practice-sprawl: error: {message}\n")
        raise SystemExit(EXIT_ERROR)


class _VersionAction(argparse.Action):
    @override
    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: str | None = None,
    ) -> None:
        sys.stdout.write(f"agent-practice-sprawl {package_version()}\n")
        parser.exit()


class _Subparsers(Protocol):
    def add_parser(
        self,
        name: str,
        *,
        parents: Sequence[_Parser] = ...,
        help: str = "",
    ) -> argparse.ArgumentParser: ...


type _Cmd = Callable[[str, str], argparse.ArgumentParser]
type _Heavy = Callable[[_Subparsers, _Parser, _Cmd], None]


def package_version() -> str:
    """Return the installed distribution version, else the checkout VERSION file."""
    from importlib.metadata import PackageNotFoundError, version as dist_version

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


def _add_guardrails(sub: _Subparsers, _common: _Parser, cmd: _Cmd) -> None:
    from agent_practice_sprawl.checks.measurement import DEFAULT_BUDGET_S
    from agent_practice_sprawl.guardrails import (
        add_arguments as add_guardrail_arguments,
    )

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
    acc = cmd("accept", "accept measured regressions")
    acc.add_argument("section")
    acc.add_argument("identities", nargs="*", metavar="identity", help="omit for every new exception")  # fmt: skip
    acc.add_argument("--reason", required=True)
    exc = cmd("exceptions", "list or propose [[exception]] entries")
    exc.add_argument("--propose", action="store_true", help="print one for each new crossing import")  # fmt: skip
    exc.add_argument("--reason", default=UNREVIEWED, help="the reason to print")
    split = cmd("split-check", "verify module splits")
    add_guardrail_arguments(sub, check, acc, exc, split)


def _add_plan_reconcile(sub: _Subparsers, _common: _Parser, _cmd: _Cmd) -> None:
    from agent_practice_sprawl.planfit import command as plan_reconcile

    plan_reconcile.add_arguments(
        sub.add_parser("plan-reconcile", help=plan_reconcile.HELP)
    )


def _add_test_select(sub: _Subparsers, common: _Parser, _cmd: _Cmd) -> None:
    from agent_practice_sprawl.testselect import command as test_select

    test_select.add_arguments(
        sub.add_parser("test-select", parents=[common], help=test_select.HELP)
    )


def _add_measure(_sub: _Subparsers, _common: _Parser, cmd: _Cmd) -> None:
    from agent_practice_sprawl.checks.measurement import DEFAULT_BUDGET_S

    meas = cmd("measure", "print a measurement")
    meas.add_argument(
        "--budget-seconds", type=_budget_seconds, default=DEFAULT_BUDGET_S
    )
    meas.add_argument("--json", action="store_true", help="the only format")


def _add_portfolio(sub: _Subparsers, _common: _Parser, _cmd: _Cmd) -> None:
    from agent_practice_sprawl.portfolio import command as portfolio

    portfolio.add_arguments(sub.add_parser("portfolio", help=portfolio.HELP))


def _add_library_search(sub: _Subparsers, _common: _Parser, _cmd: _Cmd) -> None:
    from agent_practice_sprawl.library_search import search_command as search

    search.add_arguments(sub.add_parser("library-search", help=search.HELP))


def _add_sh_scan(_sub: _Subparsers, _common: _Parser, cmd: _Cmd) -> None:
    from agent_practice_sprawl.shscan import SH_SCAN_HELP, sh_scan_arguments

    sh_scan_arguments(cmd("sh-scan", SH_SCAN_HELP))


def _add_rules(sub: _Subparsers, _common: _Parser, _cmd: _Cmd) -> None:
    from agent_practice_sprawl.rulegen import cli as rules

    rules.add_arguments(sub.add_parser("rules", help=rules.HELP))


def _add_light_commands(cmd: _Cmd) -> None:
    from agent_practice_sprawl.commands.stale_smells import PRUNABLE_SMELLS

    init = cmd("init", "write agent-practice-sprawl.toml and a baseline")
    init.add_argument("--paths", nargs="+", default=[], metavar="GLOB", help="measure only these folders, such as 'plugins/x/**' (default: all)")  # fmt: skip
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
    lint = cmd("plan-lint", "lint changed plans for a budget")
    lint.add_argument("--all", action="store_true", help="lint every plan, not only changed ones")  # fmt: skip
    cmd("adr-lint", "lint decision records in docs/adr")
    cmd("warm", "download the tree-sitter grammars once")
    perf = cmd("perf", "run the [[perf]] budgets and ratchet them")
    perf.add_argument("--name", help="run only this budget")
    perf.add_argument("--no-update", action="store_true")
    docs = cmd("doc-sprawl", "preview Markdown inventory and cleanup candidates")
    docs.add_argument("--agent-practice-docs", action="store_true", help="run the configured documentation tool's JSON cleanup dry-run")  # fmt: skip


_LIGHT_COMMANDS: Final = frozenset(
    {
        "init",
        "status",
        "audit",
        "update",
        "prune-edges",
        "prune-accepted",
        "plan-lint",
        "adr-lint",
        "warm",
        "perf",
        "doc-sprawl",
    }
)
_HEAVY_PARSERS: Final[dict[str, _Heavy]] = {
    "check": _add_guardrails,
    "accept": _add_guardrails,
    "exceptions": _add_guardrails,
    "split-check": _add_guardrails,
    "radar": _add_guardrails,
    "plan-reconcile": _add_plan_reconcile,
    "test-select": _add_test_select,
    "measure": _add_measure,
    "portfolio": _add_portfolio,
    "library-search": _add_library_search,
    "sh-scan": _add_sh_scan,
    "rules": _add_rules,
}
KNOWN_COMMANDS: Final = _LIGHT_COMMANDS | frozenset(_HEAVY_PARSERS)


def build_parser(only: str | None = None) -> argparse.ArgumentParser:
    common = _Parser(add_help=False)
    common.add_argument("--root", type=Path, default=None, help="repo root (default: current folder)")  # fmt: skip
    common.add_argument("--sidecar", type=Path, default=None, help="sidecar dir for config and state")  # fmt: skip
    parser = _Parser(prog="agent-practice-sprawl", description="Ratchet repo growth.")
    parser.add_argument(
        "--version",
        action=_VersionAction,
        nargs=0,
        help="show program's version number and exit",
    )
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)

    def cmd(name: str, help_text: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, parents=[common], help=help_text)

    if only is None or only in _LIGHT_COMMANDS:
        _add_light_commands(cmd)
    heavy = (
        (_HEAVY_PARSERS[only],)
        if only in _HEAVY_PARSERS
        else (() if only in _LIGHT_COMMANDS else dict.fromkeys(_HEAVY_PARSERS.values()))
    )
    for builder in heavy:
        builder(sub, common, cmd)
    return parser
