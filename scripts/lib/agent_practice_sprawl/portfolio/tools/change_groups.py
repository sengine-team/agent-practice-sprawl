"""Which folders of a repo change together."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches
from agent_practice_sprawl.portfolio.tools.repo_git import run_git

if TYPE_CHECKING:
    from collections import Counter

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.tool_result import ToolResult

MAX_SHARE: Final = 0.10
MIN_SIDE_COMMITS: Final = 20


def git_text(repo: Path, *args: str, ok_codes: tuple[int, ...] = (0,)) -> ToolResult:
    return run_git(args, repo, ok_codes=ok_codes)


def tracked_files(repo: Path) -> list[str] | ToolResult:
    result = git_text(repo, "ls-tree", "-r", "-z", "--name-only", "HEAD")
    if not result.ok:
        return result
    return [name for name in result.stdout.split("\0") if name]


def group_of(path: str, packages: frozenset[str]) -> str | None:
    """The outermost package holding ``path``, else its top-level folder, else ``None``."""
    parents = PurePosixPath(path).parents
    folders = [p.as_posix() for p in reversed(parents) if p.as_posix() != "."]
    for folder in folders:
        if folder in packages:
            return folder
    return folders[0] if folders else None


def ignored_globs(cfg: Config) -> tuple[str, ...]:
    """Tests, generated and vendored files: they say nothing about where code belongs."""
    return (*cfg.tests, *cfg.generated, *cfg.vendor)


def groups_per_commit(
    commit: frozenset[str], packages: frozenset[str], cfg: Config
) -> frozenset[str]:
    """The groups a commit touches."""
    skipped = ignored_globs(cfg)
    groups = (group_of(p, packages) for p in commit if not matches(p, skipped))
    return frozenset(g for g in groups if g is not None)


@dataclass(frozen=True)
class _Pair:
    first: str
    second: str
    share: float
    commits_first: int
    commits_second: int


def group_pairs(counts: Counter[str], both: Counter[tuple[str, str]]) -> list[_Pair]:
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
