"""Run each portfolio tool once over the repos and collect the week's snapshot.

The farm (each repo's source files at ``HEAD``) is built once in ``farm_dir``
and reused by the copy, helper, package and link scans. Nothing is written
inside a scanned repo: git only reads, and every tool reads the farm. A tool
that fails is recorded under ``unavailable`` and the scan goes on.
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import Config, ConfigError, parse_config
from agent_practice_sprawl.files import TEST_GLOBS, matches
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.portfolio.deps.osv import stage_lockfiles, vulnerabilities
from agent_practice_sprawl.portfolio.deps.packages import package_candidates
from agent_practice_sprawl.portfolio.deps.supply import SCANCODE_VERSION, copied_files
from agent_practice_sprawl.portfolio.reuse.clones import (
    cross_repo_groups,
    drift,
    git_last_change,
    stale,
)
from agent_practice_sprawl.portfolio.reuse.helper_groups import (
    Unavailable,
    scan_helpers,
)
from agent_practice_sprawl.portfolio.reuse.links import undeclared_links
from agent_practice_sprawl.portfolio.scorecard import scorecard_row
from agent_practice_sprawl.portfolio.tools.farm import (
    REGULAR_MODES,
    SKIPPED_GLOBS,
    build_farm,
)
from agent_practice_sprawl.portfolio.tools.repos import (
    lazy_fetch_off,
    repo_names,
    run_git,
)
from agent_practice_sprawl.portfolio.tools.scancache import CACHE_NAME, ScanCache
from agent_practice_sprawl.portfolio.tools.sizer import history_size
from agent_practice_sprawl.portfolio.tools.splits import split_candidates
from agent_practice_sprawl.readers.history import MIN_COMMITS, commit_file_sets
from agent_practice_sprawl.readers.tools import ToolResult, failed, tool_deadline

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping
    from datetime import datetime
    from pathlib import Path

    from agent_practice_sprawl.portfolio.deps.osv import Advisory
    from agent_practice_sprawl.portfolio.deps.packages import Candidate
    from agent_practice_sprawl.portfolio.deps.supply import CopiedScan
    from agent_practice_sprawl.portfolio.reuse.clones import CloneGroup
    from agent_practice_sprawl.portfolio.reuse.helper_groups import HelperGroup
    from agent_practice_sprawl.portfolio.reuse.links import Link, Unresolved
    from agent_practice_sprawl.portfolio.tools.farm import Farm
    from agent_practice_sprawl.portfolio.tools.repos import Repo
    from agent_practice_sprawl.portfolio.tools.splits import SplitCandidate

type Json = dict[str, object]

ALL_REPOS: Final = "all repos"
SCANCODE: Final = "scancode"
OSV: Final = "osv-scanner"
SCANCODE_BUDGET: Final = 600.0
"""Seconds ScanCode may run in all, across every repo, in one scan."""
TSCONFIG: Final = "tsconfig*.json"
"""TypeScript configs copied into the farm, so the import graph can resolve imports."""
SPLIT_SINCE: Final = "6.months"
"""The co-change window split candidates read."""
SCANNED_KEYS: Final = (
    "clone_groups",
    "helper_groups",
    "package_candidates",
    "splits",
    "links",
    "history",
    "copied_files",
    "vulnerabilities",
)
"""Snapshot lists whose scan can fail; ``scanned`` says which ran in full."""
FARM_KEYS: Final = (
    "clone_groups",
    "helper_groups",
    "package_candidates",
    "copied_files",
)
"""Lists read from the farm: a repo left out of it leaves them incomplete."""


@dataclass
class Clock:
    """Wall time spent per tool, in seconds."""

    spent: dict[str, float] = field(default_factory=dict[str, float])

    @contextmanager
    def tool(self, name: str) -> Generator[None]:
        start = time.monotonic()
        try:
            yield
        finally:
            self.spent[name] = self.spent.get(name, 0.0) + time.monotonic() - start

    def as_json(self) -> dict[str, object]:
        return {name: round(seconds, 2) for name, seconds in self.spent.items()}


def _repo_json(name: str, repo: Repo) -> Json:
    return {
        "id": name,
        "name": name,
        "path": str(repo.path),
        "root_commit": repo.root_commit,
        "clones": repo.clones,
        "head": repo.head,
        "last_commit": repo.last_commit,
        "mid_rebase": repo.mid_rebase,
        "languages": sorted(repo.languages),
        "toolchains": sorted(repo.toolchains),
    }


def _unavailable_json(item: Unavailable) -> Json:
    return {"repo": item.repo, "tool": item.tool, "error": item.error}


def _clone_json(group: CloneGroup, drifted: bool, untouched: bool) -> Json:
    return {
        "id": group.id,
        "repos": sorted({member[0] for member in group.members}),
        "members": [list(member) for member in group.members],
        "lines": group.lines,
        "fragments": group.fragments,
        "drift": drifted,
        "stale": untouched,
    }


def _helper_json(group: HelperGroup) -> Json:
    ident = (
        f"purpose:{group.key}"
        if group.kind == "purpose"
        else f"name:{group.label}:{group.key}"
    )
    return {
        "id": ident,
        "kind": group.kind,
        "key": group.key,
        "label": group.label,
        "repos": list(group.repos),
        "members": [[d.repo, d.path, d.line, d.name] for d in group.members],
        "purposes": list(group.purposes),
    }


def _package_json(repo: str, candidate: Candidate) -> Json:
    return {
        "id": f"{repo}:{candidate.module}",
        "repo": repo,
        "module": candidate.module,
        "instability": candidate.instability,
        "consumers": [[name, value] for name, value in candidate.consumers],
        "tests": list(candidate.tests),
    }


def _split_json(repo: str, split: SplitCandidate) -> Json:
    first, second = sorted(split.groups)
    return {
        "id": f"{repo}:{first}|{second}",
        "repo": repo,
        "groups": [first, second],
        "share": split.share,
        "commits_a": split.commits_a,
        "commits_b": split.commits_b,
        "divergences": list(split.divergences),
        "shared_deps": split.shared_deps,
    }


def _link_json(link: Link) -> Json:
    return {
        "id": f"{link.repo}:{link.path}:{link.line}:{link.into}",
        "repo": link.repo,
        "path": link.path,
        "line": link.line,
        "kind": link.kind,
        "target": link.target,
        "into": link.into,
        "outside": link.outside,
    }


def _unresolved_json(item: Unresolved) -> Json:
    return {
        "repo": item.repo,
        "path": item.path,
        "line": item.line,
        "expression": item.expression,
    }


def _copied_json(repo: str, found: CopiedScan) -> Json:
    return {
        "id": repo,
        "repo": repo,
        "files": [[f.path, list(f.holders), list(f.licenses)] for f in found.files],
        "unreadable": found.unreadable,
    }


def _advisories_json(repo: str, found: list[Advisory]) -> Json:
    return {
        "id": repo,
        "repo": repo,
        "advisories": [
            [a.ecosystem, a.package, a.version, a.ident, a.summary, a.source]
            for a in found
        ],
    }


def _cached(
    reader: Callable[[str, str], datetime],
) -> Callable[[str, str], datetime]:
    """Ask git once per file: drift and stale both read every member's age."""
    seen: dict[tuple[str, str], datetime] = {}

    def read(repo: str, path: str) -> datetime:
        key = (repo, path)
        if key not in seen:
            seen[key] = reader(repo, path)
        return seen[key]

    return read


@dataclass
class _Run:
    """What one scan has gathered so far."""

    named: dict[str, Repo]
    farm_dir: Path
    farm: Farm
    now: datetime
    clock: Clock
    owners: Mapping[Path, str] | None = None
    """Every git folder under the roots, to its repo's stable name."""
    unavailable: list[Unavailable] = field(default_factory=list[Unavailable])
    gone: set[str] = field(default_factory=set[str])
    """Tools found not installed; they are not started again this scan."""
    failed: set[str] = field(default_factory=set[str])
    """Snapshot keys whose scan did not run in full."""

    def missing(self, repo: str, tool: str, error: str, *keys: str) -> None:
        self.unavailable.append(Unavailable(repo, tool, error))
        self.failed.update(keys)

    def scanned(self) -> dict[str, object]:
        return {key: key not in self.failed for key in SCANNED_KEYS}

    def in_farm(self, name: str) -> bool:
        return (self.farm_dir / name).is_dir()


def _clones(run: _Run) -> list[Json]:
    with run.clock.tool("jscpd"):
        found = cross_repo_groups(run.farm_dir, run.farm.index)
    if isinstance(found, ToolResult):
        run.missing(ALL_REPOS, "jscpd", found.error, "clone_groups")
        return []
    with run.clock.tool("copy-ages"):
        age = _cached(git_last_change(run.named))
        return [
            _clone_json(g, drift(g, age, run.now), stale(g, age, run.now))
            for g in found
        ]


def _helpers(run: _Run) -> list[Json]:
    with run.clock.tool("helpers"):
        found = scan_helpers(run.farm, run.farm_dir)
    run.unavailable.extend(found.unavailable)
    if found.unavailable:
        run.failed.add("helper_groups")
    return [_helper_json(group) for group in found.groups]


def head_agent_practice_sprawl_toml(path: Path) -> str | ToolResult | None:
    """The text of ``agent-practice-sprawl.toml`` at ``HEAD``.

    ``None`` when the file is missing, or a ToolResult if Git fails.
    """
    names = (
        "ls-tree",
        "-z",
        "--name-only",
        "HEAD",
        "--",
        CONFIG,
    )
    listed = run_git(names, path)
    if not listed.ok:
        return listed
    if CONFIG not in listed.stdout.split("\0"):
        return None
    shown = run_git(("show", f"HEAD:{CONFIG}"), path)
    return shown.stdout if shown.ok else shown


def _head_config(run: _Run, name: str, repo: Repo) -> Config | None:
    """The repo's ``agent-practice-sprawl.toml`` at ``HEAD``, copied into its farm folder.

    ``None`` when HEAD has none, or when it cannot be read or parsed; those
    two are recorded as unavailable.
    """
    text = head_agent_practice_sprawl_toml(repo.path)
    if text is None:
        return None
    if isinstance(text, ToolResult):
        run.missing(name, "git", text.error, "package_candidates", "splits")
        return None
    try:
        cfg = parse_config(text)
    except ConfigError as error:
        run.missing(name, CONFIG, str(error), "package_candidates", "splits")
        return None
    if run.in_farm(name):
        (run.farm_dir / name / CONFIG).write_text(text, encoding="utf-8")
        _copy_tsconfigs(run, name, repo)
    return cfg


def head_tsconfigs(path: Path) -> dict[str, str] | ToolResult:
    """Each regular ``tsconfig*.json`` at ``HEAD``, by path, outside vendored folders."""
    listed = run_git(("ls-tree", "-r", "-z", "HEAD"), path)
    if not listed.ok:
        return listed
    texts: dict[str, str] = {}
    for entry in listed.stdout.split("\0"):
        meta, _, name = entry.partition("\t")
        fields = meta.split()
        if not fields or fields[0] not in REGULAR_MODES:
            continue
        if not fnmatchcase(PurePosixPath(name).name, TSCONFIG):
            continue
        if matches(name, SKIPPED_GLOBS):
            continue
        shown = run_git(("show", f"HEAD:{name}"), path)
        if not shown.ok:
            return shown
        texts[name] = shown.stdout
    return texts


def _copy_tsconfigs(run: _Run, name: str, repo: Repo) -> None:
    """Copy the repo's ``tsconfig*.json`` files at ``HEAD`` into its farm folder."""
    texts = head_tsconfigs(repo.path)
    if isinstance(texts, ToolResult):
        run.missing(name, "git", texts.error, "package_candidates")
        return
    for path, text in texts.items():
        target = run.farm_dir / name / path
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        except OSError as error:
            reason = f"could not copy {path}: {error.strerror or error}"
            run.missing(name, "farm", reason, "package_candidates")


def _packages(run: _Run, configs: dict[str, Config]) -> list[Json]:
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
            found.extend(_package_json(name, c) for c in candidates)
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


def _splits(run: _Run, configs: dict[str, Config]) -> list[Json]:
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
            found.extend(_split_json(name, s) for s in split)
    return found


def _links(run: _Run) -> tuple[list[Json], list[Json]]:
    links: list[Json] = []
    unresolved: list[Json] = []
    repos = list(run.named.values())
    with run.clock.tool("links"):
        for repo in repos:
            scan = undeclared_links(repo, repos, dest=run.farm_dir, owners=run.owners)
            links.extend(_link_json(link) for link in scan.links)
            unresolved.extend(_unresolved_json(item) for item in scan.unresolved)
            run.unavailable.extend(scan.unavailable)
            if scan.unavailable:
                run.failed.add("links")
    return links, unresolved


def _history(run: _Run) -> list[Json]:
    found: list[Json] = []
    with run.clock.tool("git-sizer"):
        for name, repo in run.named.items():
            size = history_size(repo)
            if isinstance(size, ToolResult):
                run.missing(name, "git-sizer", size.error, "history")
                continue
            found.append({"id": name, "repo": name, **size})
    return found


def _is_missing(error: str) -> bool:
    """True when the tool is not installed, so every later repo would fail the same way."""
    return error.endswith(": not found")


def _tool_failed(run: _Run, tool: str, repo: str, error: str, key: str) -> None:
    """Record a failed tool run; a tool that is not installed is noted once, for all repos."""
    if _is_missing(error):
        run.gone.add(tool)
    run.missing(ALL_REPOS if tool in run.gone else repo, tool, error, key)


def _copies_of(
    run: _Run, name: str, cfg: Config, cache: ScanCache, deadline: float
) -> Json | None:
    with run.clock.tool(SCANCODE), tool_deadline(deadline):
        files = copied_files(run.farm_dir / name, cfg, cache)
    if not isinstance(files, ToolResult):
        return _copied_json(name, files) if files.files or files.unreadable else None
    spent = f"; the {SCANCODE_BUDGET:g} s ScanCode budget for this run is spent"
    error = files.error + (spent if time.monotonic() >= deadline else "")
    _tool_failed(run, SCANCODE, name, error, "copied_files")
    return None


def _copies(run: _Run, configs: dict[str, Config], cache: ScanCache) -> list[Json]:
    """Copied library files (ScanCode) per repo, within ``SCANCODE_BUDGET`` seconds in all."""
    default = parse_config("")
    deadline = time.monotonic() + SCANCODE_BUDGET
    found = [
        _copies_of(run, name, configs.get(name, default), cache, deadline)
        for name in run.named
        if SCANCODE not in run.gone and run.in_farm(name)
    ]
    return [item for item in found if item is not None]


def _advisories_of(run: _Run, name: str, repo: Repo) -> Json | None:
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
        return _advisories_json(name, result) if result else None
    _tool_failed(run, OSV, name, result.error, "vulnerabilities")
    return None


def _advisories(run: _Run) -> list[Json]:
    """Known advisories per repo that has a lockfile at ``HEAD``."""
    found = [
        _advisories_of(run, name, repo)
        for name, repo in run.named.items()
        if OSV not in run.gone
    ]
    return [item for item in found if item is not None]


def _scorecard(run: _Run, configs: dict[str, Config]) -> list[Json]:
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
    run = _Run(named, farm_dir, farm, now, clock, owners)
    if any(item.transient for item in farm.skipped):
        run.failed.update(FARM_KEYS)
    clone_groups = _clones(run)
    helper_groups = _helpers(run)
    configs: dict[str, Config] = {}
    with clock.tool("agent-practice-sprawl.toml"):
        for name, repo in named.items():
            cfg = _head_config(run, name, repo)
            if cfg is not None:
                configs[name] = cfg
    packages = _packages(run, configs)
    splits = _splits(run, configs)
    links, unresolved = _links(run)
    history = _history(run)
    cache_path = farm_dir.parent / CACHE_NAME
    copies = _copies(run, configs, ScanCache(cache_path, SCANCODE_VERSION))
    if not vulnerability_lookup:
        run.failed.add("vulnerabilities")  # not scanned, which is not "none found"
    advisories = _advisories(run) if vulnerability_lookup else []
    scorecard = _scorecard(run, configs)
    return {
        "repos": [_repo_json(name, repo) for name, repo in named.items()],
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
        "unavailable": [_unavailable_json(item) for item in run.unavailable],
        "scanned": run.scanned(),
    }
