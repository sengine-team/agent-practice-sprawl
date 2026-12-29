"""Propose splitting a repo in two: groups that rarely change together.

A split candidate is a pair of groups (Python packages, else top-level
folders) that rarely change together yet each change often, with one
difference that says they are separate things. Everything here only reads:
git commands (``ls-tree`` and ``grep``, at ``HEAD``) run against the
scanned repo's own data.
"""

from __future__ import annotations

import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.files import matches
from agent_practice_sprawl.portfolio.tools.repos import TOOLCHAIN_MARKERS, run_git
from agent_practice_sprawl.readers.tools import ToolResult, failed

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.portfolio.tools.repos import Repo

MAX_SHARE: Final = 0.10
MIN_SIDE_COMMITS: Final = 20
MIN_SHARED_DEPS: Final = 0.20


IMPORT_LINE: Final = r"^[[:space:]]*(import|from)[[:space:]]+[A-Za-z_]"

type Divergence = Literal["toolchain", "dependencies", "security"]


@dataclass(frozen=True)
class SplitCandidate:
    repo: str
    groups: tuple[str, str]
    share: float
    """Commits touching both groups over commits touching either."""
    commits_a: int
    commits_b: int
    divergences: tuple[Divergence, ...]
    shared_deps: float | None
    """Third-party imports both groups use over those either uses; ``None`` when neither has any."""


def _git(repo: Path, *args: str, ok_codes: tuple[int, ...] = (0,)) -> ToolResult:
    return run_git(args, repo, ok_codes=ok_codes)


def _tracked(repo: Path) -> list[str] | ToolResult:
    result = _git(repo, "ls-tree", "-r", "-z", "--name-only", "HEAD")
    if not result.ok:
        return result
    return [name for name in result.stdout.split("\0") if name]


def _package_dirs(tracked: Iterable[str]) -> frozenset[str]:
    return frozenset(
        PurePosixPath(name).parent.as_posix()
        for name in tracked
        if PurePosixPath(name).name == "__init__.py"
    )


def _group_of(path: str, packages: frozenset[str]) -> str | None:
    """The outermost package holding ``path``, else its top-level folder, else ``None``."""
    parents = PurePosixPath(path).parents
    folders = [p.as_posix() for p in reversed(parents) if p.as_posix() != "."]
    for folder in folders:
        if folder in packages:
            return folder
    return folders[0] if folders else None


def _ignored_globs(cfg: Config) -> tuple[str, ...]:
    """Tests, generated and vendored files: they say nothing about where code belongs."""
    return (*cfg.tests, *cfg.generated, *cfg.vendor)


def _commit_groups(
    commit: frozenset[str], packages: frozenset[str], cfg: Config
) -> frozenset[str]:
    """The groups a commit touches."""
    skipped = _ignored_globs(cfg)
    groups = (_group_of(p, packages) for p in commit if not matches(p, skipped))
    return frozenset(g for g in groups if g is not None)


@dataclass(frozen=True)
class _Pair:
    first: str
    second: str
    share: float
    commits_first: int
    commits_second: int


def _pairs(counts: Counter[str], both: Counter[tuple[str, str]]) -> list[_Pair]:
    """Pairs of groups with enough commits on each side and a low touching share."""
    busy = sorted(g for g, n in counts.items() if n >= MIN_SIDE_COMMITS)
    found: list[_Pair] = []
    for first, second in combinations(busy, 2):
        shared = both[(first, second)]
        either = counts[first] + counts[second] - shared
        if shared / either <= MAX_SHARE:
            found.append(
                _Pair(first, second, shared / either, counts[first], counts[second])
            )
    return found


def _imported_names(line: str) -> list[str]:
    """The top-level module names one ``import`` or ``from`` line brings in."""
    words = line.strip().split()
    if words[0] == "from":
        return [words[1].split(".")[0]]
    items = line.strip().removeprefix("import").split(",")
    return [item.split()[0].split(".")[0] for item in items if item.split()]


def _imports_by_group(
    repo: Path, packages: frozenset[str], own: frozenset[str], cfg: Config
) -> dict[str, set[str]] | ToolResult:
    """Third-party top-level names that each group's Python files import.

    Test, generated and vendored files are skipped.
    """
    result = _git(
        repo,
        *("grep", "-z", "-n", "-I", "-E", "-e", IMPORT_LINE, "HEAD", "--", "*.py"),
        ok_codes=(0, 1),
    )
    if not result.ok:
        return result
    skipped = _ignored_globs(cfg)
    found: dict[str, set[str]] = {}
    for record in result.stdout.splitlines():
        parts = record.split("\0", 2)
        if len(parts) != 3:
            continue
        path = parts[0].removeprefix("HEAD:")
        group = None if matches(path, skipped) else _group_of(path, packages)
        if group is None:
            continue
        names = {n for n in _imported_names(parts[2]) if n not in own}
        found.setdefault(group, set()).update(names - sys.stdlib_module_names)
    return found


def _own_names(tracked: Iterable[str], packages: frozenset[str]) -> frozenset[str]:
    """Package folder names and top-level module names: imports of the repo's own code."""
    modules = {
        PurePosixPath(name).stem
        for name in tracked
        if name.endswith(".py") and "/" not in name
    }
    return frozenset(modules | {PurePosixPath(p).name for p in packages})


@dataclass(frozen=True)
class _Group:
    toolchains: frozenset[str]
    security: bool
    deps: frozenset[str]


def _group_facts(
    names: Iterable[str],
    tracked: Sequence[str],
    packages: frozenset[str],
    cfg: Config,
    imports: dict[str, set[str]],
) -> dict[str, _Group]:
    """Each group's toolchains, security flag and imports, from one pass over the files."""
    chains: defaultdict[str, set[str]] = defaultdict(set)
    secure: set[str] = set()
    globs = [g for m in cfg.modules if m.risk == "security" for g in m.paths]
    for name in tracked:
        marker = TOOLCHAIN_MARKERS.get(PurePosixPath(name).name)
        if marker is not None:
            chains[PurePosixPath(name).parts[0]].add(marker)
        group = _group_of(name, packages) if matches(name, globs) else None
        if group is not None:
            secure.add(group)
    return {
        g: _Group(
            frozenset(chains[PurePosixPath(g).parts[0]]),
            g in secure,
            frozenset(imports.get(g, ())),
        )
        for g in names
    }


def _shared_fraction(a: frozenset[str], b: frozenset[str]) -> float | None:
    """Imports both use over imports either uses; ``None`` unless both have some."""
    if not a or not b:
        return None
    return len(a & b) / len(a | b)


def _divergences(
    first: _Group, second: _Group
) -> tuple[tuple[Divergence, ...], float | None]:
    found: list[Divergence] = []
    if first.toolchains and second.toolchains and first.toolchains != second.toolchains:
        found.append("toolchain")
    shared = _shared_fraction(first.deps, second.deps)
    if shared is not None and shared < MIN_SHARED_DEPS:
        found.append("dependencies")
    if first.security or second.security:
        found.append("security")
    return tuple(found), shared


def _unavailable(result: ToolResult, what: str) -> ToolResult:
    return failed(f"{what}: {result.error}")


def split_candidates(
    repo: Repo, cfg: Config, commits: Sequence[frozenset[str]]
) -> list[SplitCandidate] | ToolResult:
    """Propose splitting groups that rarely change together.

    Groups are Python packages (the outermost folder with ``__init__.py``),
    else top-level folders. A pair is kept when at most 10% of the commits
    touching either touch both, each has 20 or more commits, and the pair
    differs in one way: both have toolchain markers and they differ; both
    have third-party imports and share under 20% of them; or one has a module
    with ``risk = "security"``. Files are read at ``HEAD``. When git fails the
    result is a failed ``ToolResult``, not an empty list.
    """
    tracked = _tracked(repo.path)
    if isinstance(tracked, ToolResult):
        return _unavailable(tracked, "git ls-tree")
    packages = _package_dirs(tracked)
    counts: Counter[str] = Counter()
    both: Counter[tuple[str, str]] = Counter()
    for commit in commits:
        touched = sorted(_commit_groups(commit, packages, cfg))
        counts.update(touched)
        both.update(combinations(touched, 2))
    pairs = _pairs(counts, both)
    if not pairs:
        return []
    imports = _imports_by_group(repo.path, packages, _own_names(tracked, packages), cfg)
    if isinstance(imports, ToolResult):
        return _unavailable(imports, "git grep")
    names = {g for pair in pairs for g in (pair.first, pair.second)}
    facts = _group_facts(names, tracked, packages, cfg, imports)
    found: list[SplitCandidate] = []
    for pair in pairs:
        divergences, shared = _divergences(facts[pair.first], facts[pair.second])
        if divergences:
            found.append(
                SplitCandidate(
                    repo.name,
                    (pair.first, pair.second),
                    pair.share,
                    pair.commits_first,
                    pair.commits_second,
                    divergences,
                    shared,
                )
            )
    return found
