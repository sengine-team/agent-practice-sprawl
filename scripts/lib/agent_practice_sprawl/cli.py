"""The ``agent-practice-sprawl`` command: pick a command, run it, and turn errors into exit codes."""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import BaselineError
from agent_practice_sprawl.commands.common import EXIT_ERROR, CliError
from agent_practice_sprawl.commands.parser import (
    KNOWN_COMMANDS,
    build_parser,
    package_version,
)
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Sequence

type _Handler = Callable[[argparse.Namespace], int]


def _views(name: str) -> _Handler:
    from agent_practice_sprawl.commands import views

    return {
        "audit": views.audit_command,
        "status": views.status_command,
        "plan-lint": views.plan_lint_command,
        "adr-lint": views.adr_lint_command,
        "measure": views.measure_command,
        "exceptions": views.exceptions_command,
        "warm": views.warm_command,
        "sh-scan": views.sh_scan_command,
    }[name]


def _updates(name: str) -> _Handler:
    from agent_practice_sprawl.commands import update

    return {
        "update": update.update_command,
        "accept": update.accept_command,
        "perf": update.perf_command,
    }[name]


def _load(name: str) -> _Handler | None:
    if name in {
        "audit",
        "status",
        "plan-lint",
        "adr-lint",
        "measure",
        "exceptions",
        "warm",
        "sh-scan",
    }:
        return _views(name)
    if name in {"update", "accept", "perf"}:
        return _updates(name)
    loader = _LOADERS.get(name)
    return None if loader is None else loader()


def _init() -> _Handler:
    from agent_practice_sprawl.commands.init import init_command

    return init_command


def _check() -> _Handler:
    from agent_practice_sprawl.commands.check import check_command

    return check_command


def _prune_edges() -> _Handler:
    from agent_practice_sprawl.commands.prune_edges import prune_edges_command

    return prune_edges_command


def _prune_accepted() -> _Handler:
    from agent_practice_sprawl.commands.prune_accepted import prune_accepted_command

    return prune_accepted_command


def _plan_reconcile() -> _Handler:
    from agent_practice_sprawl.planfit import command as plan_reconcile

    return plan_reconcile.cli_main


def _test_select() -> _Handler:
    from agent_practice_sprawl.commands.select_tests import test_select_command

    return test_select_command


def _portfolio() -> _Handler:
    from agent_practice_sprawl.portfolio import command as portfolio

    return portfolio.cli_main


def _library_search() -> _Handler:
    from agent_practice_sprawl.library_search import search_command as search

    return search.cli_main


def _rules() -> _Handler:
    from agent_practice_sprawl.rulegen import cli as rules

    return rules.cli_main


def _doc_sprawl() -> _Handler:
    from agent_practice_sprawl import doc_sprawl

    return doc_sprawl.cli_main


def _split_check() -> _Handler:
    from agent_practice_sprawl.guardrails import split_check_command

    return split_check_command


_LOADERS: Final[dict[str, Callable[[], _Handler]]] = {
    "init": _init,
    "check": _check,
    "prune-edges": _prune_edges,
    "prune-accepted": _prune_accepted,
    "plan-reconcile": _plan_reconcile,
    "test-select": _test_select,
    "portfolio": _portfolio,
    "library-search": _library_search,
    "rules": _rules,
    "doc-sprawl": _doc_sprawl,
    "split-check": _split_check,
}


_CORE_ERRORS: Final = (
    CliError,
    ConfigError,
    BaselineError,
    subprocess.CalledProcessError,
    OSError,
)


def _is_deferred_cli_error(error: Exception) -> bool:
    from agent_practice_sprawl.guardrails import GuardrailError
    from agent_practice_sprawl.perf import PerfError
    from agent_practice_sprawl.ratchet.update import AcceptError

    return isinstance(error, (GuardrailError, PerfError, AcceptError))


def _failed(error: Exception) -> int:
    sys.stderr.write(f"agent-practice-sprawl: error: {' '.join(str(error).split())}\n")
    return EXIT_ERROR


def _parse_args(raw: list[str]) -> argparse.Namespace | int:
    if raw == ["--version"]:
        sys.stdout.write(f"agent-practice-sprawl {package_version()}\n")
        return 0
    only = raw[0] if raw and raw[0] in KNOWN_COMMANDS else None
    try:
        return build_parser(only).parse_args(raw)
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else EXIT_ERROR


def main(argv: Sequence[str] | None = None) -> int:
    """Run a command. Exit codes: 0 pass, 1 enforced regression, 2 error.

    Delegated previews preserve the documentation tool's exit status.
    """
    raw = sys.argv[1:] if argv is None else list(argv)
    try:
        parsed = _parse_args(raw)
        if isinstance(parsed, int):
            return parsed
        handler: _Handler = _load(parsed.command) or parsed.run
        return handler(parsed)
    except _CORE_ERRORS as error:
        return _failed(error)
    except Exception as error:
        if _is_deferred_cli_error(error):
            return _failed(error)
        raise
