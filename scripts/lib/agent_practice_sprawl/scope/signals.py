"""Module scope signals read from the import graph: clusters, consumers, prefixes."""

from __future__ import annotations

import ast
from collections import defaultdict
from functools import cache
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches as glob_matches
from agent_practice_sprawl.lines import module_of
from agent_practice_sprawl.readers.astgrep import SURFACE_PREFIX

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.astgrep import Match
    from agent_practice_sprawl.readers.graph import FileEdge

CLUSTER_SUFFIXES: Final = (".py", ".ts", ".tsx", ".mts", ".cts")
CLUSTER_MIN_FILES: Final = 5
CLUSTER_RATIO: Final = 0.2
NEW_CLUSTER_MIN_FILES: Final = 3
PREFIX_MIN_FILES: Final = 3


def _excluded(path: str, cfg: Config) -> bool:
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
        and not _excluded(path, cfg)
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


def consumers_by_module(
    edges: Iterable[FileEdge], cfg: Config, *, module: str | None = None
) -> dict[str, set[str]]:
    """Index cross-module consumers by the module they import.

    ``unassigned`` counts as an importer. Edges that touch a generated or
    vendored file at either end are ignored.
    """

    @cache
    def owner(path: str) -> str | None:
        return None if _excluded(path, cfg) else module_of(cfg, path)

    found: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        imported = owner(edge.imported)
        if imported is None or (module is not None and imported != module):
            continue
        importer = owner(edge.importer)
        if importer is not None and importer != imported:
            found[imported].add(importer)
    return dict(found)


def module_consumers(module: str, edges: Iterable[FileEdge], cfg: Config) -> set[str]:
    """Return the other modules that import files of the requested module."""
    return consumers_by_module(edges, cfg, module=module).get(module, set())


def _prefix(path: str) -> tuple[str, str] | None:
    """Return ``(folder, prefix)`` for a file, or None when it has no prefix."""
    posix = PurePosixPath(path)
    stem = posix.stem
    if stem.startswith("."):
        return None
    for index, char in enumerate(stem):
        if char in "_-":
            if index == 0:
                return None
            return posix.parent.as_posix(), stem[:index]
    return None


type PrefixGroup = tuple[str, list[str]]


def prefix_groups(
    files: list[str], edges: list[FileEdge], unpackaged: Collection[str] = ()
) -> list[PrefixGroup]:
    """Return prefix groups with no imports between groups."""
    independent, _linked = classify_prefix_groups(files, edges, unpackaged)
    return independent


def classify_prefix_groups(
    files: list[str], edges: list[FileEdge], unpackaged: Collection[str] = ()
) -> tuple[list[PrefixGroup], list[PrefixGroup]]:
    """Find file-name prefix groups of at least 3 files in one folder.

    The prefix is the stem before its first ``_`` or ``-``. The returned
    name is ``"<folder>/<prefix>"``, or just the prefix for a file at the
    repo root. Callers must drop generated and vendored files first; this
    function takes no config. Files in ``unpackaged`` still form groups, but
    the import check skips them: with no import edges it cannot judge them.
    Return independent groups and groups connected by imports separately.
    Both lists are sorted by folder and prefix, with sorted member paths.
    """
    grouped: dict[tuple[str, str], list[str]] = defaultdict(list)
    for path in sorted(set(files)):
        key = _prefix(path)
        if key is not None:
            grouped[key].append(path)
    kept = {
        key: paths for key, paths in grouped.items() if len(paths) >= PREFIX_MIN_FILES
    }
    loose = set(unpackaged)
    owner = {
        path: key for key, paths in kept.items() for path in paths if path not in loose
    }
    connected: set[tuple[str, str]] = set()
    for edge in edges:
        source = owner.get(edge.importer)
        target = owner.get(edge.imported)
        if source is not None and target is not None and source != target:
            connected |= {source, target}
    independent: list[PrefixGroup] = []
    linked: list[PrefixGroup] = []
    for (folder, prefix), paths in sorted(kept.items()):
        name = prefix if folder == "." else f"{folder}/{prefix}"
        groups = linked if (folder, prefix) in connected else independent
        groups.append((name, paths))
    return independent, linked


SURFACE_GROWTH_PERCENT: Final = 30


def _surface_kind(rule: str) -> str | None:
    """Return the word right after ``surface-`` in a rule id, or None."""
    if not rule.startswith(SURFACE_PREFIX):
        return None
    return rule[len(SURFACE_PREFIX) :].split("-", 1)[0] or None


def surface(module_files: set[str], matches: list[Match]) -> dict[str, int]:
    """Count the module's public surface matches by kind.

    The kind is the word after ``surface-`` in the rule id: ``export``,
    ``route``, ``cli`` or ``pub``. Callers must drop generated and vendored
    files from ``module_files`` first; this function takes no config.
    """
    counts: dict[str, int] = {}
    for found in matches:
        kind = _surface_kind(found.rule)
        if kind is not None and found.path in module_files:
            counts[kind] = counts.get(kind, 0) + 1
    return counts


def surface_signal(
    now: dict[str, int], base: dict[str, int] | None
) -> tuple[bool, str]:
    """Decide whether the public surface grew enough to flag the module.

    Fires when the total is more than 30% above the baseline total (exactly
    30% does not fire), or when a kind with matches now is missing from the
    baseline or was 0 there. With no baseline it never fires. Returns
    ``(fired, reason)``.
    """
    if base is None:
        return False, "no baseline; public surface not compared"
    for kind in sorted(now):
        if now[kind] > 0 and base.get(kind, 0) == 0:
            return True, f"new public surface kind: {kind} ({now[kind]})"
    total_now = sum(now.values())
    total_base = sum(base.values())
    summary = f"public surface {total_now}, baseline {total_base}"
    if total_now * 100 > total_base * (100 + SURFACE_GROWTH_PERCENT):
        return True, f"{summary}: grew more than 30%"
    return False, summary


def module_capabilities(module_files: set[str], caps: dict[str, set[str]]) -> set[str]:
    """Return the union of capabilities over the module's files.

    Callers must drop generated and vendored files from ``module_files``
    first; this function takes no config.
    """
    found: set[str] = set()
    for path in module_files:
        found |= caps.get(path, set())
    return found
