"""Section ``module-cycles``: charter modules that import each other in a loop.

Each cycle is one entry, keyed by its sorted module names joined with ``+`` and
valued by the number of module edges inside it. The ``unassigned`` and
``tests`` catch-alls hold no design boundary, so they are left out. A cycle
whose every member lists all the others in ``cycles_allowed`` is an info note,
not an entry.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING, Final, cast

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.cycles.scc import (
    module_graph,
    shortest_cycle,
    strongly_connected,
)
from agent_practice_sprawl.lines import module_of

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.cycles.scc import FileEdge, ModuleGraph

MODULE_CYCLES: Final = "module-cycles"
CYCLE_PATHS: Final = "module-cycle-paths"
"""Extra key: each cycle's hops, one file pair per hop, for the finding text."""
CYCLE_NOTES: Final = "module-cycle-notes"
"""Extra key: info notes for cycles that ``cycles_allowed`` accepts."""


@dataclass(frozen=True)
class ModuleCycles:
    counts: dict[str, int]
    paths: dict[str, str]
    notes: tuple[str, ...]


def _allowed(cfg: Config, members: tuple[str, ...]) -> bool:
    listed = {m.name: {a.module for a in m.cycles_allowed} for m in cfg.modules}
    return all(set(members) - {name} <= listed.get(name, set()) for name in members)


def _path(graph: ModuleGraph, members: tuple[str, ...]) -> str:
    hops = pairwise(shortest_cycle(graph, members))
    return "; ".join(
        f"{a} -> {b} ({graph[a][b].importer} -> {graph[a][b].imported})"
        for a, b in hops
    )


def module_cycles(cfg: Config, edges: Iterable[FileEdge]) -> ModuleCycles:
    """Every module cycle in ``edges``, split into counted and allowed."""
    graph = module_graph(edges, lambda p: module_of(cfg, p), CHARTERLESS_MODULES)
    counts: dict[str, int] = {}
    paths: dict[str, str] = {}
    notes: list[str] = []
    for members in strongly_connected(graph):
        key = "+".join(members)
        inside = set(members)
        path = _path(graph, members)
        if _allowed(cfg, members):
            notes.append(f"module cycle {key} allowed by cycles_allowed: {path}")
            continue
        counts[key] = sum(t in inside for s in members for t in graph.get(s, {}))
        paths[key] = path
    return ModuleCycles(counts, paths, tuple(notes))


def cycle_detail(
    section: str, ident: str, value: int, was: str, extra: Mapping[str, object]
) -> str | None:
    """The finding detail for ``module-cycles``, else ``None``."""
    if section != MODULE_CYCLES:
        return None
    paths = extra.get(CYCLE_PATHS)
    path = (
        cast("dict[str, object]", paths).get(ident) if isinstance(paths, dict) else None
    )
    return f"{value} module edges in the cycle (baseline {was}); cut one hop: {path}"
