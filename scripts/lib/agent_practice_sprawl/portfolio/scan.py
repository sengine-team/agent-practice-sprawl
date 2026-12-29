"""Run each portfolio tool once over the repos and collect the week's snapshot.

The farm (each repo's source files at ``HEAD``) is built once in ``farm_dir``
and reused by the copy, helper, package and link scans. Nothing is written
inside a scanned repo: git only reads, and every tool reads the farm. A tool
that fails is recorded under ``unavailable`` and the scan goes on.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.portfolio.code_steps import (
    clone_step,
    helper_step,
    history_step,
    link_step,
    package_step,
    split_step,
)
from agent_practice_sprawl.portfolio.deps.supply import SCANCODE_VERSION
from agent_practice_sprawl.portfolio.head_configs import write_head_configs
from agent_practice_sprawl.portfolio.run_state import Clock, PortfolioRun
from agent_practice_sprawl.portfolio.scorecard import scorecard_row
from agent_practice_sprawl.portfolio.snapshot_json import (
    Json,
    repo_json,
    unavailable_json,
)
from agent_practice_sprawl.portfolio.supply_steps import advisory_step, copy_step
from agent_practice_sprawl.portfolio.tools.farm import build_farm
from agent_practice_sprawl.portfolio.tools.repos import repo_names
from agent_practice_sprawl.portfolio.tools.scancache import CACHE_NAME, ScanCache

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.portfolio.tools.repos import Repo
FARM_KEYS: Final = (
    "clone_groups",
    "helper_groups",
    "package_candidates",
    "copied_files",
)
"""Lists read from the farm: a repo left out of it leaves them incomplete."""


def _scorecard(run: PortfolioRun, configs: dict[str, Config]) -> list[Json]:
    rows: list[Json] = []
    with run.clock.tool("scorecard"):
        for name, cfg in configs.items():
            row = scorecard_row(name, run.named[name].path, cfg)
            if isinstance(error := row.get("error"), str):
                run.missing(name, "scorecard", error)
            rows.append(row)
    return rows


def scan(
    repos: list[Repo],
    now: datetime,
    farm_dir: Path,
    clock: Clock,
    *,
    owners: Mapping[Path, str] | None = None,
    vulnerability_lookup: bool = True,
) -> Json:
    """Scan ``repos`` and return the snapshot body, without date or timings.

    ``farm_dir`` is an empty folder outside every scanned repo; the caller
    deletes it. ``clock`` collects the time spent in each tool. ``owners``
    maps every git folder under the roots to its repo's stable name, so
    links into clones that are not read, or into repos not scanned, are
    still attributed. ScanCode results are cached by blob sha in the folder
    that holds ``farm_dir``, which is the state folder in a real run. A transient farm skip leaves the farm scans marked
    not scanned; a lasting one, such as the size cap, is only a note.
    """
    named = repo_names(repos)
    with clock.tool("farm"):
        farm = build_farm(repos, farm_dir)
    run = PortfolioRun(named, farm_dir, farm, now, clock, owners)
    if any(item.transient for item in farm.skipped):
        run.failed.update(FARM_KEYS)
    clone_groups = clone_step(run)
    helper_groups = helper_step(run)
    configs: dict[str, Config] = {}
    with clock.tool("agent-practice-sprawl.toml"):
        for name, repo in named.items():
            cfg = write_head_configs(run, name, repo)
            if cfg is not None:
                configs[name] = cfg
    packages = package_step(run, configs)
    splits = split_step(run, configs)
    links, unresolved = link_step(run)
    history = history_step(run)
    cache_path = farm_dir.parent / CACHE_NAME
    copies = copy_step(run, configs, ScanCache(cache_path, SCANCODE_VERSION))
    if not vulnerability_lookup:
        run.failed.add("vulnerabilities")  # not scanned, which is not "none found"
    advisories = advisory_step(run) if vulnerability_lookup else []
    scorecard = _scorecard(run, configs)
    return {
        "repos": [repo_json(name, repo) for name, repo in named.items()],
        "skipped": [
            {"repo": s.repo, "reason": s.reason, "transient": s.transient}
            for s in farm.skipped
        ],
        "clone_groups": clone_groups,
        "helper_groups": helper_groups,
        "package_candidates": packages,
        "splits": splits,
        "links": links,
        "unresolved": unresolved,
        "history": history,
        "copied_files": copies,
        "vulnerabilities": advisories,
        "vulnerability_lookup": vulnerability_lookup,
        "scorecard": scorecard,
        "unavailable": [unavailable_json(item) for item in run.unavailable],
        "scanned": run.scanned(),
    }
