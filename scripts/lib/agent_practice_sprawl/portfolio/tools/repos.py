"""Find the portfolio's repos: git repos under the roots with recent commits.

Every git folder directly under a root is probed. Folders that share a root
commit are clones (or worktrees) of one repo, and that repo gets one stable
name, so its ids stay the same from week to week:

- the basename of ``remote.origin.url``, without ``.git``, when a clone sets
  one (the shortest such basename, ties broken alphabetically, when clones
  disagree);
- otherwise the shortest folder name among the clones, ties broken
  alphabetically;
- when two root commits end up with one name, one keeps it and the others get
  ``-<first 8 characters of their root commit>`` added. The one that keeps it
  is the repo with a full (not shallow) clone, then the one with more clones,
  then the older root commit, then the smaller root commit hash. A shallow
  clone or an unrelated repo that shares the name therefore never renames the
  established repo.

The code is read from the most recently committed active clone, which can
change from week to week; the name does not. Names count every clone under
the roots, active or not, excluded or not, so a clone going quiet does not
rename the repo.

Edge cases:

- A repo with several root commits (unrelated histories merged in) is keyed
  by the smallest root commit hash. Merging in another history with a smaller
  hash re-keys it, but the name, from the origin or the folder names, stays.
- A shallow clone reports its shallow boundary as its root commit, so it
  counts as a repo of its own. When its name clashes with the full clone's,
  the full clone keeps the name and the shallow one gets the suffix.
- A clone on a stale branch still shares the root commit and is collapsed
  into the repo; it is read only if it holds the newest commit.
- ``exclude`` names folders. A folder with a listed name is left out; its
  other clones are still scanned, and one may carry the stable name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.portfolio.tools.repo_git import git_line, run_git
from agent_practice_sprawl.portfolio.tools.repo_names import RepoFolder, stable_names

if TYPE_CHECKING:
    from collections.abc import Iterable

    from agent_practice_sprawl.portfolio.tools.repo_config import PortfolioConfig

ACTIVE_DAYS: Final = 60
ABSENT_OBJECT: Final = "object not present locally (partial clone)"
MID_OPERATION_PATHS: Final = ("rebase-merge", "rebase-apply", "MERGE_HEAD")
LANGUAGES: Final[dict[str, str]] = {
    ".py": "python",
    ".rs": "rust",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".sh": "shell",
    ".bash": "shell",
    ".go": "go",
    ".java": "java",
    ".c": "c",
    ".h": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".hpp": "cpp",
}
TOOLCHAIN_MARKERS: Final[dict[str, str]] = {
    "uv.lock": "uv",
    "Cargo.toml": "cargo",
    "package.json": "npm",
    "CMakeLists.txt": "cmake",
    "Makefile": "make",
}


@dataclass(frozen=True)
class Repo:
    path: Path
    """The clone that is read: the most recently committed active one."""
    name: str
    """The stable name; see the module docstring."""
    root_commit: str
    head: str
    last_commit: str
    """Committer date of ``HEAD``, UTC, ISO 8601."""
    languages: frozenset[str]
    toolchains: frozenset[str]
    mid_rebase: bool = False
    """True when a rebase or merge was in progress; the repo is read at ``HEAD``."""
    clones: int = 1
    """Git folders under the roots that share the root commit, this one included."""


@dataclass(frozen=True)
class Portfolio:
    repos: list[Repo]
    """The active repos, one per root commit, sorted by the path read."""
    owners: dict[Path, str]
    """Every git folder under the roots, before ``exclude`` and the activity
    filter, mapped to its repo's stable name."""


def _mid_rebase(repo: Path) -> bool:
    for name in MID_OPERATION_PATHS:
        located = git_line(repo, "rev-parse", "--git-path", name)
        if located is not None and (repo / located).exists():
            return True
    return False


def _tracked_files(repo: Path) -> list[str]:
    result = run_git(("ls-tree", "-r", "-z", "--name-only", "HEAD"), repo)
    return [name for name in result.stdout.split("\0") if name] if result.ok else []


def _languages(files: list[str]) -> frozenset[str]:
    suffixes = (PurePosixPath(name).suffix for name in files)
    return frozenset(LANGUAGES[suffix] for suffix in suffixes if suffix in LANGUAGES)


def _toolchains(files: list[str]) -> frozenset[str]:
    return frozenset(
        TOOLCHAIN_MARKERS[name] for name in files if name in TOOLCHAIN_MARKERS
    )


def origin_name(url: str) -> str | None:
    """The repo name in a remote URL: its last path part without ``.git``."""
    trimmed = url.strip().rstrip("/").removesuffix("/.git")
    name = re.split(r"[/:\\]", trimmed)[-1].removesuffix(".git")
    return name if name not in {"", ".", ".."} else None


def _probe(path: Path) -> RepoFolder | None:
    """Return cheap facts for the git folder at ``path``, or ``None`` if git cannot read it."""
    head = git_line(path, "rev-parse", "HEAD")
    roots = git_line(path, "rev-list", "--max-parents=0", "HEAD")
    stamp = git_line(path, "log", "-1", "--format=%ct", "HEAD")
    if not head or not roots or not stamp or not stamp.isdigit():
        return None
    url = git_line(path, "config", "--get", "remote.origin.url")
    origin = origin_name(url) if url else None
    root = min(roots.split())
    shallow = git_line(path, "rev-parse", "--is-shallow-repository") == "true"
    root_stamp = git_line(path, "log", "-1", "--format=%ct", root)
    root_at = int(root_stamp) if root_stamp and root_stamp.isdigit() else 0
    return RepoFolder(path, root, head, int(stamp), origin, shallow, root_at)


def _build(folder: RepoFolder, name: str, clones: int) -> Repo:
    """Read the full repo facts, at ``HEAD``, for the clone that is read."""
    files = _tracked_files(folder.path)
    committed = datetime.fromtimestamp(folder.committed_at, UTC)
    return Repo(
        path=folder.path,
        name=name,
        root_commit=folder.root_commit,
        head=folder.head,
        last_commit=committed.isoformat(),
        languages=_languages(files),
        toolchains=_toolchains([f for f in files if "/" not in f]),
        mid_rebase=_mid_rebase(folder.path),
        clones=clones,
    )


def _git_dirs(cfg: PortfolioConfig) -> list[Path]:
    """Every folder directly under a root that holds ``.git``, in root order."""
    found: list[Path] = []
    for root in cfg.roots:
        try:
            children = sorted(root.iterdir())
        except OSError:
            continue  # unreadable, missing or not a folder: skip this root
        found.extend(
            child for child in children if child.is_dir() and (child / ".git").exists()
        )
    return found


def discover(cfg: PortfolioConfig, now: datetime) -> Portfolio:
    """Return the active repos and the owner of every git folder under the roots.

    A repo is active when a clone not excluded has a commit in the last
    ``ACTIVE_DAYS`` days; the newest such clone is read (on a tie, the first
    in root and folder order). ``now`` must be timezone-aware.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    groups: dict[str, list[RepoFolder]] = {}
    for path in _git_dirs(cfg):
        folder = _probe(path)
        if folder is not None:
            groups.setdefault(folder.root_commit, []).append(folder)
    names = stable_names(groups)
    owners = {f.path: names[root] for root, fs in groups.items() for f in fs}
    cutoff = (now - timedelta(days=ACTIVE_DAYS)).timestamp()
    repos: list[Repo] = []
    for root, folders in groups.items():
        active = [
            f
            for f in folders
            if f.path.name not in cfg.exclude and f.committed_at >= cutoff
        ]
        if active:
            newest = max(active, key=lambda f: f.committed_at)
            repos.append(_build(newest, names[root], len(folders)))
    return Portfolio(sorted(repos, key=lambda repo: repo.path), owners)


def find_repos(cfg: PortfolioConfig, now: datetime) -> list[Repo]:
    """Return the active repos, one per root commit; see ``discover``."""
    return discover(cfg, now).repos


def repo_names(repos: Iterable[Repo]) -> dict[str, Repo]:
    """Map each repo's stable name to it; a clashing name gets a number."""
    named: dict[str, Repo] = {}
    for repo in repos:
        name = repo.name
        suffix = 1
        while name in named:
            suffix += 1
            name = f"{repo.name}-{suffix}"
        named[name] = repo
    return named
