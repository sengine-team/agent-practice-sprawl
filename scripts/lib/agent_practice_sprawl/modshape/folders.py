"""Section ``folder-sprawl``: crowded directories and disallowed top-level directories."""

from __future__ import annotations

from collections import Counter
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import listed_files

if TYPE_CHECKING:
    from agent_practice_sprawl.config import Config

FOLDER_SPRAWL: Final = "folder-sprawl"
_IGNORED_ROOTS: Final = frozenset({".agent-practice-sprawl", ".git"})


def folder_sprawl(root: Path, cfg: Config) -> dict[str, int]:
    """Count direct files per directory and flag disallowed top-level directories."""
    max_files = cfg.hygiene.max_files_per_dir
    allowed_top = frozenset(cfg.hygiene.allowed_top_dirs)
    if max_files <= 0 and not allowed_top:
        return {}

    dir_counts: Counter[str] = Counter()
    top_dirs: set[str] = set()
    for rel in listed_files(root):
        parts = PurePosixPath(rel).parts
        if not parts or parts[0] in _IGNORED_ROOTS:
            continue
        parent = "." if len(parts) == 1 else "/".join(parts[:-1])
        dir_counts[parent] += 1
        if len(parts) > 1 and not parts[0].startswith("."):
            top_dirs.add(parts[0])

    counts: dict[str, int] = {}
    if max_files > 0:
        for rel_dir, count in sorted(dir_counts.items()):
            if count > max_files:
                counts[f"dir:{rel_dir}"] = count
    if allowed_top:
        for name in sorted(top_dirs):
            if name not in allowed_top:
                counts[f"top-dir:{name}"] = 1
    return counts


def folder_sprawl_detail(
    section: str, ident: str, value: int, was: str, cfg: Config
) -> str | None:
    """Format a ``folder-sprawl`` finding's detail string."""
    if section != FOLDER_SPRAWL:
        return None
    if ident.startswith("dir:"):
        return f"{value} files (baseline {was}, limit {cfg.hygiene.max_files_per_dir})"
    if ident.startswith("top-dir:"):
        return f"top-level directory not in [hygiene] allowed_top_dirs (baseline {was})"
    return None
