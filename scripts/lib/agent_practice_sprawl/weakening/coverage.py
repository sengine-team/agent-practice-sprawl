"""Which files a module owns, and whether one set of globs covers another."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import is_source, matches
from agent_practice_sprawl.lines import module_of
from agent_practice_sprawl.readers.gitcalls import run_git

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Config, Module

UNASSIGNED: Final = "unassigned"
TESTS_MODULE: Final = "tests"
GLOB_META: Final = "*?["


@dataclass(frozen=True)
class RepoFiles:
    """Tracked and current source/test paths used to verify split coverage."""

    cur_source: tuple[str, ...]
    cur_test: tuple[str, ...]
    head_unassigned: frozenset[str]


def _decode_z(raw: bytes | None) -> list[str]:
    if not raw:
        return []
    return [part.decode("utf-8", errors="replace") for part in raw.split(b"\0") if part]


def collect_repo_files(root: Path, head: Config, cur: Config) -> RepoFiles | None:
    """Read current and HEAD file inventories for path-drop and unassigned checks."""
    cur_out = run_git(root, "ls-files", "-co", "--exclude-standard", "-z")
    if cur_out is None:
        return None
    listed = sorted({p for p in _decode_z(cur_out) if (root / p).is_file()})
    cur_src = tuple(p for p in listed if is_source(p, cur) or is_source(p, head))
    cur_tst = tuple(
        p for p in listed if matches(p, cur.tests) or matches(p, head.tests)
    )
    head_ls = _decode_z(run_git(root, "ls-tree", "-r", "--name-only", "-z", "HEAD"))
    head_un = frozenset(
        p for p in head_ls if is_source(p, head) and module_of(head, p) == UNASSIGNED
    )
    return RepoFiles(cur_src, cur_tst, head_un)


def _has_meta(text: str) -> bool:
    return any(ch in text for ch in GLOB_META)


def _covered_recursive(child: str, parent: str) -> bool:
    p_dir, sep, p_tail = parent.partition("/**/")
    if (
        not sep
        or _has_meta(p_dir)
        or "/" in p_tail
        or not child.startswith(f"{p_dir}/")
    ):
        return False
    suffix = p_tail[1:]
    return child.endswith(f"/{p_tail}") or (
        p_tail.startswith("*") and not _has_meta(suffix) and child.endswith(suffix)
    )


def glob_covered_by(child: str, parent: str) -> bool:
    """Return True only when every path matching ``child`` must match ``parent``."""
    if (
        not child
        or not parent
        or ".." in PurePosixPath(child).parts
        or ".." in PurePosixPath(parent).parts
    ):
        return False
    if child == parent or parent == "**":
        return True
    if parent.endswith("/**"):
        prefix = parent[:-2]
        return child.startswith(prefix) and len(child) > len(prefix)
    return (
        matches(child, (parent,))
        if not _has_meta(child)
        else _covered_recursive(child, parent)
    )


def module_covered_by(child: Module, parent: Module) -> bool:
    """Return True when ``child`` covers the same or narrower paths/tests as ``parent``."""
    if not child.paths and not child.tests:
        return False
    p_ok = all(any(glob_covered_by(g, pg) for pg in parent.paths) for g in child.paths)
    p_tests = (
        (*parent.tests, *parent.paths) if parent.name == TESTS_MODULE else parent.tests
    )
    return p_ok and all(
        any(glob_covered_by(g, pg) for pg in p_tests) for g in child.tests
    )
