"""The steps that ask outside databases about copied files and advisories."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.portfolio.deps.osv import stage_lockfiles, vulnerabilities
from agent_practice_sprawl.portfolio.deps.supply import copied_files
from agent_practice_sprawl.portfolio.run_state import PortfolioRun, tool_failed
from agent_practice_sprawl.portfolio.snapshot_json import (
    Json,
    advisories_json,
    copied_json,
)
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.readers.tools import tool_deadline

if TYPE_CHECKING:
    from agent_practice_sprawl.portfolio.tools.repos import Repo
    from agent_practice_sprawl.portfolio.tools.scancache import ScanCache
SCANCODE: Final = "scancode"
OSV: Final = "osv-scanner"
SCANCODE_BUDGET: Final = 600.0
"""Seconds ScanCode may run in all, across every repo, in one scan."""


def _copies_of(
    run: PortfolioRun, name: str, cfg: Config, cache: ScanCache, deadline: float
) -> Json | None:
    with run.clock.tool(SCANCODE), tool_deadline(deadline):
        files = copied_files(run.farm_dir / name, cfg, cache)
    if not isinstance(files, ToolResult):
        return copied_json(name, files) if files.files or files.unreadable else None
    spent = f"; the {SCANCODE_BUDGET:g} s ScanCode budget for this run is spent"
    error = files.error + (spent if time.monotonic() >= deadline else "")
    tool_failed(run, SCANCODE, name, error, "copied_files")
    return None


def copy_step(
    run: PortfolioRun, configs: dict[str, Config], cache: ScanCache
) -> list[Json]:
    """Copied library files (ScanCode) per repo, within ``SCANCODE_BUDGET`` seconds in all."""
    default = parse_config("")
    deadline = time.monotonic() + SCANCODE_BUDGET
    found = [
        _copies_of(run, name, configs.get(name, default), cache, deadline)
        for name in run.named
        if SCANCODE not in run.gone and run.in_farm(name)
    ]
    return [item for item in found if item is not None]


def _advisories_of(run: PortfolioRun, name: str, repo: Repo) -> Json | None:
    folder = run.farm_dir / name
    staged = stage_lockfiles(repo, folder)
    if isinstance(staged, ToolResult):
        run.missing(name, "git", staged.error, "vulnerabilities")
        return None
    if not staged:
        return None  # no lockfile at HEAD: nothing for osv-scanner to read
    with run.clock.tool(OSV):
        result = vulnerabilities(folder)
    if not isinstance(result, ToolResult):
        return advisories_json(name, result) if result else None
    tool_failed(run, OSV, name, result.error, "vulnerabilities")
    return None


def advisory_step(run: PortfolioRun) -> list[Json]:
    """Known advisories per repo that has a lockfile at ``HEAD``."""
    found = [
        _advisories_of(run, name, repo)
        for name, repo in run.named.items()
        if OSV not in run.gone
    ]
    return [item for item in found if item is not None]
