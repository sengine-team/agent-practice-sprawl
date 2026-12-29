"""Groups of files in a module that share no import."""

from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches as glob_matches

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.graph import FileEdge

CLUSTER_SUFFIXES: Final = (".py", ".ts", ".tsx", ".mts", ".cts")
CLUSTER_MIN_FILES: Final = 5
CLUSTER_RATIO: Final = 0.2
NEW_CLUSTER_MIN_FILES: Final = 3


def excluded(path: str, cfg: Config) -> bool:
    return glob_matches(path, cfg.generated) or glob_matches(path, cfg.vendor)


def _is_trivial_statement(node: ast.stmt) -> bool:
    """Return True for a docstring, ``__all__`` or ``from __future__`` statement."""
    if isinstance(node, ast.Expr):
        return isinstance(node.value, ast.Constant) and isinstance(
            node.value.value, str
        )
    if isinstance(node, ast.ImportFrom):
        return node.module == "__future__" and node.level == 0
    if isinstance(node, ast.Assign):
        return all(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets)
    if isinstance(node, ast.AnnAssign | ast.AugAssign):
        return isinstance(node.target, ast.Name) and node.target.id == "__all__"
    return False


def trivial_inits(root: Path, files: Iterable[str]) -> set[str]:
    """Return the ``__init__.py`` files that hold no code worth a cluster.

    A file is trivial when it is empty or holds only a docstring, comments,
    ``__all__`` or ``from __future__`` lines. A file that cannot be read or
    parsed is not trivial, so it still counts.
    """
    found: set[str] = set()
    for path in files:
        if PurePosixPath(path).name != "__init__.py":
            continue
        try:
            tree = ast.parse((root / path).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        if all(_is_trivial_statement(node) for node in tree.body):
            found.add(path)
    return found


def clusters(
    module: str,
    files: list[str],
    edges: list[FileEdge],
    cfg: Config,
    unpackaged: Collection[str] = (),
) -> list[frozenset[str]]:
    """Group the module's Python and TypeScript files by import links.

    Edges are read as undirected and count only when both ends are kept
    files. Generated and vendored files are left out, and so are files of a
    language with no import graph. ``unpackaged`` lists Python files that no
    package holds; the graph cannot read them, so they are treated like a
    language with no graph and left out. Callers also list empty-style
    ``__init__.py`` files (see ``trivial_inits``) there, so carving off
    packages cannot lower the ratio. Isolated files are clusters of one. The
    result is sorted by size (largest first), then by smallest file name.
    """
    del module  # the caller passes the module's own files
    skipped = set(unpackaged)
    kept = {
        path
        for path in files
        if path.endswith(CLUSTER_SUFFIXES)
        and path not in skipped
        and not excluded(path, cfg)
    }
    parent = {path: path for path in kept}

    def find(path: str) -> str:
        while parent[path] != path:
            parent[path] = parent[parent[path]]
            path = parent[path]
        return path

    for edge in edges:
        if edge.importer in kept and edge.imported in kept:
            parent[find(edge.importer)] = find(edge.imported)
    groups: dict[str, set[str]] = defaultdict(set)
    for path in kept:
        groups[find(path)].add(path)
    found = [frozenset(group) for group in groups.values()]
    return sorted(found, key=lambda group: (-len(group), min(group)))


def big_cluster_count(cl: list[frozenset[str]]) -> int:
    """Return how many clusters hold at least 3 files.

    This is the unit the baseline stores and ``cluster_signal`` compares.
    """
    return sum(len(group) >= NEW_CLUSTER_MIN_FILES for group in cl)


def baseline_cluster_signal(
    cl: list[frozenset[str]], baseline_count: int | None
) -> tuple[bool, str]:
    """Decide whether the module grew a new cluster of 3+ files.

    Fires only when ``baseline_count`` is known and the number of clusters
    with at least 3 files exceeds ``max(baseline_count, 1)``: one connected
    group is healthy. Returns ``(fired, reason)``.
    """
    big = big_cluster_count(cl)
    if baseline_count is not None and big > max(baseline_count, 1):
        return True, f"{big} clusters of 3+ files, up from {baseline_count}"
    return False, "no new cluster of 3+ files"


def cluster_signal(
    cl: list[frozenset[str]], baseline_count: int | None
) -> tuple[bool, str]:
    """Decide whether the clusters show a module that should split.

    Fires when the clusters cover at least 5 files and their count over the
    file count is above 0.2. It also fires when ``baseline_count`` is known
    and the number of clusters with at least 3 files exceeds
    ``max(baseline_count, 1)``: one connected group is healthy.
    ``baseline_count`` is that number, as ``big_cluster_count`` returns it.
    Returns ``(fired, reason)``.
    """
    total = sum(len(group) for group in cl)
    if total < 2:
        return False, "fewer than 2 files in a graph language; no clusters measured"
    grew, reason = baseline_cluster_signal(cl, baseline_count)
    if grew:
        return True, reason
    ratio = len(cl) / total
    summary = f"{len(cl)} clusters over {total} files (ratio {ratio:.2f})"
    return total >= CLUSTER_MIN_FILES and ratio > CLUSTER_RATIO, summary
