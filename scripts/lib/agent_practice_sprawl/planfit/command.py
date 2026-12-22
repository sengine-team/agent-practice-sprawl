"""The ``agent-practice-sprawl plan-reconcile`` subcommand."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.planfit import ReconcileError, reconcile

if TYPE_CHECKING:
    import argparse

HELP: Final = "compare a plan's budgets with what landed between two commits"
EXIT_CODES: Final = {"ok": 0, "over": 1, "unreadable": 3}
"""Exit 2 stays argparse's usage error, so a bad call never reads as ``unreadable``."""


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the options of ``plan-reconcile`` to its subcommand parser."""
    parser.add_argument("plan", help="the plan, relative to --root")
    parser.add_argument("--base", required=True, help="the commit before the plan's first unit merged")  # fmt: skip
    parser.add_argument("--head", default="HEAD", help="the checked-out commit (default: HEAD)")  # fmt: skip
    parser.add_argument("--root", type=Path, default=None, help="repo root (default: current folder)")  # fmt: skip
    parser.add_argument("--format", choices=("text", "json"), default="text")


def cli_main(args: argparse.Namespace) -> int:
    """Print one record per plan row; exit 0 ok, 1 over, 3 unreadable."""
    root: Path = args.root or Path.cwd()
    plan: str = args.plan
    base: str = args.base
    head: str = args.head
    try:
        report = reconcile(root, plan, base, head)
    except (ReconcileError, OSError, ValueError) as exc:
        sys.stderr.write(f"agent-practice-sprawl: plan-reconcile: {exc}\n")
        record: dict[str, object] = {
            "plan": plan, "base": base, "head": head,
            "rows": [], "result": "unreadable", "error": str(exc),
        }  # fmt: skip
        if args.format == "json":
            sys.stdout.write(json.dumps(record) + "\n")
        return EXIT_CODES["unreadable"]
    if args.format == "json":
        sys.stdout.write(json.dumps(asdict(report)) + "\n")
    else:
        for row in report.rows:
            figures = f"planned {row.planned} limit {row.limit} measured {row.measured}"
            detail = f" ({row.detail})" if row.detail else ""
            sys.stdout.write(f"{row.state}  {row.item}: {figures}{detail}\n")
        sys.stdout.write(f"result: {report.result}\n")
    return EXIT_CODES[report.result]
