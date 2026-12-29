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

    paths = [PurePosixPath(rel).parts for rel in listed_files(root)]
    paths = [parts for parts in paths if parts and parts[0] not in _IGNORED_ROOTS]
    counts: dict[str, int] = {}
    if max_files > 0:
        sizes = Counter("/".join(parts[:-1]) or "." for parts in paths)
        counts |= {f"dir:{d}": n for d, n in sorted(sizes.items()) if n > max_files}
    if allowed_top:
        tops = {parts[0] for parts in paths if len(parts) > 1}
        extra = [t for t in sorted(tops - allowed_top) if not t.startswith(".")]
        counts |= {f"top-dir:{name}": 1 for name in extra}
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
