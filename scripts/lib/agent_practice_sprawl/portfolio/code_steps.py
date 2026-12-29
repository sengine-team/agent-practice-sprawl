"""The steps that read code: clones, helpers, packages, splits, links and history."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.files import TEST_GLOBS
from agent_practice_sprawl.portfolio.deps.packages import package_candidates
from agent_practice_sprawl.portfolio.reuse.clones import (
    cross_repo_groups,
    drift,
    git_last_change,
    stale,
)
from agent_practice_sprawl.portfolio.reuse.helper_scan import scan_helpers
from agent_practice_sprawl.portfolio.reuse.links import undeclared_links
from agent_practice_sprawl.portfolio.run_state import ALL_REPOS, PortfolioRun, cached
from agent_practice_sprawl.portfolio.snapshot_json import (
    Json,
    clone_json,
    helper_json,
    link_json,
    package_json,
    split_json,
    unresolved_json,
)
from agent_practice_sprawl.portfolio.tools.repo_git import lazy_fetch_off, run_git
from agent_practice_sprawl.portfolio.tools.sizer import history_size
from agent_practice_sprawl.portfolio.tools.splits import split_candidates
from agent_practice_sprawl.readers.history import MIN_COMMITS, commit_file_sets
from agent_practice_sprawl.readers.tool_result import ToolResult, failed

if TYPE_CHECKING:
    from pathlib import Path
SPLIT_SINCE: Final = "6.months"
"""The co-change window split candidates read."""


def clone_step(run: PortfolioRun) -> list[Json]:
    with run.clock.tool("jscpd"):
        found = cross_repo_groups(run.farm_dir, run.farm.index)
    if isinstance(found, ToolResult):
        run.missing(ALL_REPOS, "jscpd", found.error, "clone_groups")
        return []
    with run.clock.tool("copy-ages"):
        age = cached(git_last_change(run.named))
        return [
            clone_json(g, drift(g, age, run.now), stale(g, age, run.now)) for g in found
        ]


def helper_step(run: PortfolioRun) -> list[Json]:
    with run.clock.tool("helpers"):
        found = scan_helpers(run.farm, run.farm_dir)
    run.unavailable.extend(found.unavailable)
    if found.unavailable:
        run.failed.add("helper_groups")
    return [helper_json(group) for group in found.groups]


def package_step(run: PortfolioRun, configs: dict[str, Config]) -> list[Json]:
    found: list[Json] = []
    with run.clock.tool("packages"):
        for name, cfg in configs.items():
            if not run.in_farm(name):
                continue
            candidates = package_candidates(run.farm_dir / name, cfg)
            if isinstance(candidates, ToolResult):
                run.missing(
                    name, "import graph", candidates.error, "package_candidates"
                )
                continue
            found.extend(package_json(name, c) for c in candidates)
    return found


def commit_history(path: Path) -> list[frozenset[str]] | ToolResult | None:
    """The commits split candidates read, ``None`` for nothing to report, or git's failure.

    ``None`` means a shallow clone or fewer than ``MIN_COMMITS`` commits in
    the window. ``commit_file_sets`` returns ``None`` for those and for a git
    failure alike, so the cases are told apart here: shallowness first, then
    the commit count when it gives nothing.
    """
    shallow = run_git(("rev-parse", "--is-shallow-repository"), path)
    if not shallow.ok:
        return shallow
    if shallow.stdout.strip() != "false":
        return None
    with lazy_fetch_off():
        commits = commit_file_sets(path, since=SPLIT_SINCE)
    if commits is not None:
        return commits
    counted = run_git(
        ("rev-list", "--count", "--no-merges", f"--since={SPLIT_SINCE}", "HEAD"), path
    )
    if not counted.ok:
        return counted
    number = counted.stdout.strip()
    if number.isdigit() and int(number) < MIN_COMMITS:
        return None
    return failed(
        f"git log: could not read {SPLIT_SINCE} of commits (failed or timed out)"
    )


def split_step(run: PortfolioRun, configs: dict[str, Config]) -> list[Json]:
    default = replace(parse_config(""), tests=TEST_GLOBS)
    found: list[Json] = []
    with run.clock.tool("splits"):
        for name, repo in run.named.items():
            commits = commit_history(repo.path)
            if commits is None:
                continue  # under 20 commits in 6 months, or a shallow clone
            if isinstance(commits, ToolResult):
                run.missing(name, "git", commits.error, "splits")
                continue
            split = split_candidates(repo, configs.get(name, default), commits)
            if isinstance(split, ToolResult):
                run.missing(name, "git", split.error, "splits")
                continue
            found.extend(split_json(name, s) for s in split)
    return found


def link_step(run: PortfolioRun) -> tuple[list[Json], list[Json]]:
    links: list[Json] = []
    unresolved: list[Json] = []
    repos = list(run.named.values())
    with run.clock.tool("links"):
        for repo in repos:
            scan = undeclared_links(repo, repos, dest=run.farm_dir, owners=run.owners)
            links.extend(link_json(link) for link in scan.links)
            unresolved.extend(unresolved_json(item) for item in scan.unresolved)
            run.unavailable.extend(scan.unavailable)
            if scan.unavailable:
                run.failed.add("links")
    return links, unresolved


def history_step(run: PortfolioRun) -> list[Json]:
    found: list[Json] = []
    with run.clock.tool("git-sizer"):
        for name, repo in run.named.items():
            size = history_size(repo)
            if isinstance(size, ToolResult):
                run.missing(name, "git-sizer", size.error, "history")
                continue
            found.append({"id": name, "repo": name, **size})
    return found
