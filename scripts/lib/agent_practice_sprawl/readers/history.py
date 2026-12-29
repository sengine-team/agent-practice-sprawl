"""Find files that change together across modules, from git history."""

from __future__ import annotations

import subprocess
from collections import Counter
from itertools import combinations
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches
from agent_practice_sprawl.lines import module_of
from agent_practice_sprawl.readers.tools import time_left

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Config

GIT_TIMEOUT: Final = 60.0
MIN_COMMITS: Final = 20


def _git(root: Path, *args: str) -> str | None:
    """Run git in ``root`` and return stdout, or None on any failure."""
    limit = time_left(GIT_TIMEOUT)
    if limit <= 0:
        return None
    try:
        done = subprocess.run(
            ["git", "-c", "core.quotepath=off", *args],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=limit,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def commit_file_sets(
    root: Path, since: str = "6.months", max_files: int = 30
) -> list[frozenset[str]] | None:
    """Return the file set of each non-merge commit since ``since``.

    Returns None when git fails, the clone is shallow, or the window holds
    fewer than 20 commits. That count is taken after merges are excluded and
    before big commits are dropped, so a repo of large commits still counts as
    having history. Commits that touch more than ``max_files`` files, and
    commits that touch none, are left out. None covers a shallow clone, too few
    commits, a git failure and no time left in the thread's deadline. Renames
    split a file's history, because ``--name-only`` shows the new path only.
    File names that contain a newline are not supported. Never raises.
    """
    shallow = _git(root, "rev-parse", "--is-shallow-repository")
    if shallow is None or shallow.strip() != "false":
        return None
    log = _git(
        root,
        "log",
        "--no-merges",
        "--name-only",
        "--format=%x00",
        f"--since={since}",
    )
    if log is None:
        return None
    records = log.split("\0")[1:]
    if len(records) < MIN_COMMITS:
        return None
    sets = (frozenset(line for line in rec.splitlines() if line) for rec in records)
    return [files for files in sets if 0 < len(files) <= max_files]


def _eligible(cfg: Config, path: str) -> bool:
    """Return True when a path takes part in co-change.

    Generated, vendored and test files are out: tests change with their code.
    ``unassigned`` counts as a module like any other. Deleted files are real
    history and stay here; the caller filters them.
    """
    if matches(path, cfg.generated) or matches(path, cfg.vendor):
        return False
    return not matches(path, cfg.tests)


def cochange_pairs(
    commits: list[frozenset[str]],
    cfg: Config,
    min_shared: int = 5,
    min_coupling: float = 0.30,
) -> list[tuple[str, str, int, float]]:
    """Return file pairs in different modules that change together.

    Each pair is ``(file_a, file_b, shared, coupling)`` with the files in
    sorted order. Coupling is ``shared / mean(revs_a, revs_b)``, the code-maat
    definition; revisions count over the given commits. Pairs sort by
    coupling, then shared count, both highest first, then by name.
    """
    revs: Counter[str] = Counter()
    shared: Counter[tuple[str, str]] = Counter()
    for commit in commits:
        files = sorted(path for path in commit if _eligible(cfg, path))
        revs.update(files)
        shared.update(combinations(files, 2))
    pairs: list[tuple[str, str, int, float]] = []
    for (first, second), count in shared.items():
        if count < min_shared or module_of(cfg, first) == module_of(cfg, second):
            continue
        coupling = count / ((revs[first] + revs[second]) / 2)
        if coupling >= min_coupling:
            pairs.append((first, second, count, coupling))
    pairs.sort(key=lambda p: (-p[3], -p[2], p[0], p[1]))
    return pairs
