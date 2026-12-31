"""What a module offers and who uses it."""

from __future__ import annotations

from collections import defaultdict
from functools import cache
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.lines import module_of
from agent_practice_sprawl.readers.astgrep import SURFACE_PREFIX
from agent_practice_sprawl.scope.clustering import excluded

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.graph import FileEdge
    from agent_practice_sprawl.readers.matches import Match


def consumers_by_module(
    edges: Iterable[FileEdge], cfg: Config, *, module: str | None = None
) -> dict[str, set[str]]:
    """Index cross-module consumers by the module they import.

    ``unassigned`` counts as an importer. Edges that touch a generated or
    vendored file at either end are ignored.
    """

    @cache
    def owner(path: str) -> str | None:
        return None if excluded(path, cfg) else module_of(cfg, path)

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


SURFACE_GROWTH_PERCENT: Final = 30


def _surface_kind(rule: str) -> str | None:
    """Return the word right after ``surface-`` in a rule id, or None."""
    if not rule.startswith(SURFACE_PREFIX):
        return None
    return rule[len(SURFACE_PREFIX) :].split("-", 1)[0] or None


def surface_by_path(matches: Iterable[Match]) -> dict[str, dict[str, int]]:
    """Index public surface match counts by file path, then kind."""
    by_path: dict[str, dict[str, int]] = {}
    for found in matches:
        kind = _surface_kind(found.rule)
        if kind is not None:
            counts = by_path.setdefault(found.path, {})
            counts[kind] = counts.get(kind, 0) + 1
    return by_path


def surface_for_files(
    module_files: set[str], by_path: Mapping[str, Mapping[str, int]]
) -> dict[str, int]:
    """Sum pre-indexed public surface counts across ``module_files``."""
    counts: dict[str, int] = {}
    for path in module_files:
        for kind, count in by_path.get(path, {}).items():
            counts[kind] = counts.get(kind, 0) + count
    return counts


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
