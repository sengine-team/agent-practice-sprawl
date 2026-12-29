"""The ``agent-practice-sprawl`` command: pick a command, run it, and turn errors into exit codes."""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl import doc_sprawl
from agent_practice_sprawl.baseline import BaselineError
from agent_practice_sprawl.commands.check import check_command
from agent_practice_sprawl.commands.common import EXIT_ERROR, CliError
from agent_practice_sprawl.commands.init import init_command
from agent_practice_sprawl.commands.parser import build_parser
from agent_practice_sprawl.commands.prune_accepted import prune_accepted_command
from agent_practice_sprawl.commands.prune_edges import prune_edges_command
from agent_practice_sprawl.commands.select_tests import test_select_command
from agent_practice_sprawl.commands.update import (
    accept_command,
    perf_command,
    update_command,
)
from agent_practice_sprawl.commands.views import (
    adr_lint_command,
    audit_command,
    exceptions_command,
    measure_command,
    plan_lint_command,
    sh_scan_command,
    status_command,
    warm_command,
)
from agent_practice_sprawl.guardrails import GuardrailError, split_check_command
from agent_practice_sprawl.library_search import search_command as search
from agent_practice_sprawl.perf import PerfError
from agent_practice_sprawl.planfit import command as plan_reconcile
from agent_practice_sprawl.portfolio import command as portfolio
from agent_practice_sprawl.ratchet.update import AcceptError
from agent_practice_sprawl.rulegen import cli as rules
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from collections.abc import Sequence


_COMMANDS: Final = {
    "init": init_command,
    "check": check_command,
    "audit": audit_command,
    "status": status_command,
    "update": update_command,
    "prune-edges": prune_edges_command,
    "prune-accepted": prune_accepted_command,
    "accept": accept_command,
    "plan-lint": plan_lint_command,
    "plan-reconcile": plan_reconcile.cli_main,
    "test-select": test_select_command,
    "adr-lint": adr_lint_command,
    "measure": measure_command,
    "exceptions": exceptions_command,
    "perf": perf_command,
    "warm": warm_command,
    "portfolio": portfolio.cli_main,
    "library-search": search.cli_main,
    "sh-scan": sh_scan_command,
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
        args = build_parser().parse_args(None if argv is None else list(argv))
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
