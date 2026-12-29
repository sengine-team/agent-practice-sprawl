"""The weekly ``agent-practice-sprawl portfolio`` run: scan, propose, write the snapshot and report."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.names import APP
from agent_practice_sprawl.portfolio.repo_proposals import SPLIT_WEEKS
from agent_practice_sprawl.portfolio.report import proposals, render_markdown
from agent_practice_sprawl.portfolio.run_state import Clock
from agent_practice_sprawl.portfolio.scan import scan
from agent_practice_sprawl.portfolio.score_text import (
    add_weekly_deltas,
    scorecard_lines,
)
from agent_practice_sprawl.portfolio.snapshot import (
    load_snapshots_since,
    write_report,
    write_snapshot,
)
from agent_practice_sprawl.portfolio.tools.repo_config import load_portfolio_config
from agent_practice_sprawl.portfolio.tools.repos import discover

if TYPE_CHECKING:
    from collections.abc import Generator

    from agent_practice_sprawl.portfolio.proposal import Proposal
    from agent_practice_sprawl.portfolio.tools.repo_config import PortfolioConfig

CONFIG_NAME: Final = "portfolio.toml"
STATE_NAME: Final = "portfolio"
LOOKBACK_WEEKS: Final = 2 * SPLIT_WEEKS
"""ISO weeks of earlier snapshots read for streaks: the longest streak needed
(8 weeks, for splits), doubled so weeks whose scan did not run, which a
streak passes over, cannot push needed weeks out of the window."""
FARM_PREFIX: Final = ".farm-"
LOCK_NAME: Final = ".lock"
HELP: Final = "scan many repos and write the weekly proposals"


class PortfolioBusyError(BlockingIOError):
    """Raised when another portfolio run holds the state folder's lock.

    The lock is taken without blocking, so this is a ``BlockingIOError``, and
    ``agent-practice-sprawl`` prints it, as any ``OSError``, as one line and exits 2.
    """


@contextmanager
def state_lock(state: Path) -> Generator[None]:
    """Hold an exclusive ``fcntl`` lock on ``state/.lock`` for the block.

    The lock file stays after the run; removing it would let two runs lock
    two different files. Raises ``PortfolioBusyError`` at once when another
    run holds the lock.
    """
    if sys.platform == "win32":
        raise OSError("portfolio requires POSIX file locking; run it in WSL on Windows")
    import fcntl

    state.mkdir(parents=True, exist_ok=True)
    path = state / LOCK_NAME
    with path.open("a", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise PortfolioBusyError(
                f"another agent-practice-sprawl portfolio run holds {path}; try again when it ends"
            ) from error
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _xdg(variable: str, fallback: str) -> Path:
    """``$variable`` when it is an absolute path, else ``~/<fallback>``, per the XDG spec."""
    value = os.environ.get(variable, "")
    return (
        Path(value) if value and Path(value).is_absolute() else Path.home() / fallback
    )


def default_config() -> Path:
    """``$XDG_CONFIG_HOME/agent-practice-sprawl/portfolio.toml``."""
    return _xdg("XDG_CONFIG_HOME", ".config") / APP / CONFIG_NAME


def default_state() -> Path:
    """``$XDG_STATE_HOME/agent-practice-sprawl/portfolio``, where each run writes."""
    return _xdg("XDG_STATE_HOME", ".local/state") / APP / STATE_NAME


def clock_for(day: date) -> datetime:
    """The time the rules use: now for today, else the end of ``day`` in UTC."""
    now = datetime.now(UTC)
    if day == now.date():
        return now
    return datetime(day.year, day.month, day.day, tzinfo=UTC) + timedelta(days=1)


def remove_leftover_farms(state: Path) -> list[Path]:
    """Delete ``.farm-*`` folders an earlier, killed run left in ``state``.

    Each path is resolved first, and only a folder whose parent is ``state``
    itself is removed, so a link named ``.farm-*`` pointing elsewhere is left.
    Returns the folders removed.
    """
    root = state.resolve()
    removed: list[Path] = []
    for child in sorted(root.iterdir()):
        if not child.name.startswith(FARM_PREFIX) or child.is_symlink():
            continue
        target = child.resolve()
        if target.parent == root and target.is_dir():
            shutil.rmtree(target)
            removed.append(target)
    return removed


def lookback_start(day: date) -> date:
    """The Monday ``LOOKBACK_WEEKS`` ISO weeks before ``day``'s week."""
    year, week, _ = day.isocalendar()
    return date.fromisocalendar(year, week, 1) - timedelta(weeks=LOOKBACK_WEEKS)


@dataclass(frozen=True)
class Outcome:
    snapshot: dict[str, object]
    markdown: str


def _proposal_json(p: Proposal) -> dict[str, object]:
    return {
        "kind": p.kind,
        "id": p.ident,
        "title": p.title,
        "evidence": list(p.evidence),
        "next_step": p.next_step,
        "held": p.held,
        "needed": p.needed,
    }


def _remove_after_failure(farm: Path, error: BaseException) -> None:
    """Remove the farm after the scan raised, keeping ``error`` the one raised.

    A cleanup failure is added to ``error`` as a note instead of replacing it.
    """
    try:
        shutil.rmtree(farm)
    except OSError as cleanup:
        error.add_note(f"also could not remove the farm {farm}: {cleanup}")


def _scan_in_farm(
    cfg: PortfolioConfig, state: Path, now: datetime, clock: Clock
) -> dict[str, object]:
    """Find the repos and scan them in a farm folder made, and removed, in ``state``."""
    with clock.tool("find-repos"):
        found = discover(cfg, now)
    remove_leftover_farms(state)
    farm = Path(tempfile.mkdtemp(prefix=FARM_PREFIX, dir=state))
    try:
        snapshot = scan(
            found.repos,
            now,
            farm,
            clock,
            owners=found.owners,
            vulnerability_lookup=cfg.vulnerability_lookup,
        )
    except BaseException as error:
        _remove_after_failure(farm, error)
        raise
    shutil.rmtree(farm)
    return snapshot


def _with_scorecard(markdown: str, snapshot: dict[str, object]) -> str:
    table = scorecard_lines(snapshot)
    return (
        markdown + "\n## Scorecard\n\n" + "\n".join(table) + "\n" if table else markdown
    )


def run_portfolio(
    *, config: Path, state: Path, day: date, history: Path | None = None
) -> Outcome:
    """Scan the repos ``config`` names and write ``<day>.json`` and ``<day>.md`` in ``state``.

    Raises ``PortfolioConfigError`` before anything is written when the config
    is missing or invalid, and ``PortfolioBusyError`` when another run holds
    ``state/.lock``; the lock is held for the whole run, so leftover farms are
    only removed by the run that holds it. The farm is a folder made in
    ``state`` for this run and removed at the end, whether the scan finished
    or not. Earlier snapshots are read from ``history``, else ``state``.
    """
    started = time.monotonic()
    cfg = load_portfolio_config(config)
    now = clock_for(day)
    clock = Clock()
    with state_lock(state):
        earlier = load_snapshots_since(history or state, lookback_start(day))
        snapshot = _scan_in_farm(cfg, state, now, clock)
        snapshot["date"] = day.isoformat()
        add_weekly_deltas(snapshot, day, earlier)
        found = proposals(snapshot, earlier)
        snapshot["proposals"] = [_proposal_json(p) for p in found if not p.watching]
        snapshot["watching"] = [_proposal_json(p) for p in found if p.watching]
        clock.spent["total"] = time.monotonic() - started
        snapshot["timings"] = clock.as_json()
        markdown = _with_scorecard(render_markdown(snapshot, found), snapshot)
        write_snapshot(state, day.isoformat(), snapshot)
        write_report(state, day.isoformat(), markdown)
    return Outcome(snapshot, markdown)


def _day(text: str) -> date:
    """Parse ``--date``; argparse prints a bad value as a usage error and exits 2."""
    try:
        return date.fromisoformat(text)
    except ValueError as error:
        message = f"must be YYYY-MM-DD, got {text!r}"
        raise argparse.ArgumentTypeError(message) from error


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the options of ``agent-practice-sprawl portfolio`` to its subcommand parser."""
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="portfolio.toml (default: $XDG_CONFIG_HOME/agent-practice-sprawl/portfolio.toml)",
    )
    parser.add_argument(
        "--date", type=_day, default=None, help="YYYY-MM-DD (default: today, UTC)"
    )
    parser.add_argument("--format", choices=("md", "json"), default="md")


def cli_main(args: argparse.Namespace) -> int:
    """Run ``agent-practice-sprawl portfolio`` and print the report, or the snapshot as JSON.

    Raises ``PortfolioConfigError`` for a bad config and ``PortfolioBusyError``
    for a busy state folder; ``agent-practice-sprawl`` prints either as one line and exits 2.
    """
    given: Path | None = args.config
    day: date | None = args.date
    outcome = run_portfolio(
        config=given or default_config(),
        state=default_state(),
        day=day or datetime.now(UTC).date(),
        history=default_state(),
    )
    if args.format == "json":
        sys.stdout.write(json.dumps(outcome.snapshot, indent=2, sort_keys=True) + "\n")
    else:
        sys.stdout.write(outcome.markdown)
    return 0
