"""The ``agent-practice-sprawl library-search`` subcommand: arguments, input checks and the report file."""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import load_config
from agent_practice_sprawl.library_search.fetching import http_fetch, throttled
from agent_practice_sprawl.library_search.library_search import search
from agent_practice_sprawl.library_search.search_report import Header, render_report
from agent_practice_sprawl.library_search.search_terms import (
    parse_ecosystems,
    portfolio_roots,
    repo_names,
    validate_terms,
)
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.portfolio.command import default_config
from agent_practice_sprawl.reuse.license_table import load_table

if TYPE_CHECKING:
    import argparse

    from agent_practice_sprawl.library_search.fetching import Fetch
    from agent_practice_sprawl.reuse.license_table import Ship

HELP: Final = "search package registries for a library before building one"
DEFAULT_ECOSYSTEMS: Final = "pypi,npm,crates"
"""GitHub is opt-in: add ``github`` to ``--ecosystems``."""


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the options of ``agent-practice-sprawl library-search`` to its subcommand parser."""
    parser.add_argument(
        "--terms", required=True, help="1 to 5 generic words; the only text sent"
    )
    parser.add_argument(
        "--ecosystems",
        default=DEFAULT_ECOSYSTEMS,
        help="comma list of pypi, npm, crates, github (default: %(default)s)",
    )
    parser.add_argument(
        "--need", default="", help="one sentence for the report; never sent anywhere"
    )
    parser.add_argument(
        "--out", required=True, type=Path, help="report path (Markdown)"
    )
    parser.add_argument(
        "--roots",
        type=Path,
        nargs="+",
        default=[],
        help="folders of repos whose names terms must not match "
        "(default: the roots in portfolio.toml)",
    )
    parser.add_argument(
        "--root", type=Path, default=None, help="repo root (default: current folder)"
    )


def make_fetch() -> Fetch:
    """The real network fetch, throttled for crates.io."""
    return throttled(http_fetch)


def _ship(root: Path) -> Ship:
    """``[licenses] ship`` of the repo's agent-practice-sprawl.toml; ``private`` when there is none."""
    if not (root / CONFIG).is_file():
        return "private"
    policy = load_config(root).reuse.licenses
    return policy.ship if policy else "private"


def cli_main(args: argparse.Namespace) -> int:
    """Write the candidate report to ``--out``.

    Raises ``SearchInputError`` for refused terms or an unknown ecosystem;
    ``agent-practice-sprawl`` prints it as one line and exits 2.
    """
    root: Path = args.root or Path.cwd()
    out: Path = args.out
    roots = portfolio_roots(default_config(), args.roots)
    terms = validate_terms(args.terms, repo_names(roots))
    ecosystems = parse_ecosystems(args.ecosystems)
    ship = _ship(root)
    found = search(terms, ecosystems, make_fetch())
    header = Header(args.need, terms, datetime.now(UTC).date(), ecosystems, ship)
    report = render_report(header, found, load_table())
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    sys.stdout.write(f"wrote {out}\n")
    return 0
