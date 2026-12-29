"""Modules many others depend on that also hold many decisions."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.audit.model import IntegrationHotspot
from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.lines import is_test_module, module_of
from agent_practice_sprawl.modshape.fan import module_links
from agent_practice_sprawl.readers.depcruise_graph import ts_file_edges
from agent_practice_sprawl.readers.grimp_graph import (
    graph_python_files,
    python_file_edges,
)
from agent_practice_sprawl.readers.package_coverage import python_packages
from agent_practice_sprawl.readers.tool_result import ToolResult

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.graph import FileEdge

HOTSPOT_MIN_DEGREE: Final = 3
HOTSPOT_MIN_DECISIONS: Final = 50


def collect_edges(
    root: Path, cfg: Config, source_files: Sequence[str], notes: list[str]
) -> list[FileEdge]:
    edges: list[FileEdge] = []
    py_files = graph_python_files(source_files, cfg)
    if py_files:
        found = python_packages(root, py_files, cfg.python_roots)
        py_result = python_file_edges(root, cfg, found=found)
        if isinstance(py_result, ToolResult):
            notes.append(f"python import graph unavailable: {py_result.error}")
        else:
            edges.extend(py_result)
    ts_result = ts_file_edges(root, cfg)
    if isinstance(ts_result, ToolResult):
        notes.append(f"typescript import graph unavailable: {ts_result.error}")
    else:
        edges.extend(ts_result)
    return edges


def _boundary_edge_counts(
    cfg: Config, edges: Sequence[FileEdge], test_set: set[str]
) -> Counter[str]:
    counts: Counter[str] = Counter()
    for edge in edges:
        if edge.importer in test_set or edge.imported in test_set:
            continue
        source = module_of(cfg, edge.importer)
        target = module_of(cfg, edge.imported)
        if source == target or is_test_module(source) or is_test_module(target):
            continue
        counts[source] += 1
        counts[target] += 1
    return counts


def integration_hotspots(
    cfg: Config,
    edges: Sequence[FileEdge],
    test_files: Sequence[str],
    decisions: Counter[str],
    top: int,
) -> tuple[IntegrationHotspot, ...]:
    test_set = set(test_files)
    importers, imported = module_links(cfg, edges, test_set)
    boundary_counts = _boundary_edge_counts(cfg, edges, test_set)
    candidate_modules = (
        {m.name for m in cfg.modules} | set(importers) | set(imported) | set(decisions)
    )
    all_hotspots: list[IntegrationHotspot] = []
    for mod in candidate_modules:
        if mod in CHARTERLESS_MODULES or is_test_module(mod):
            continue
        fan_in = len(importers.get(mod, ()))
        fan_out = len(imported.get(mod, ()))
        dec = decisions.get(mod, 0)
        score = (fan_in + fan_out) * dec
        if score <= 0:
            continue
        all_hotspots.append(
            IntegrationHotspot(
                module=mod,
                fan_in=fan_in,
                fan_out=fan_out,
                boundary_edges=boundary_counts.get(mod, 0),
                decisions=dec,
                integration_score=score,
                hub_pressure=fan_in * fan_out,
            )
        )
    strict = [
        h
        for h in all_hotspots
        if (h.fan_in + h.fan_out) >= HOTSPOT_MIN_DEGREE
        and h.decisions >= HOTSPOT_MIN_DECISIONS
    ]
    selected = strict if strict else all_hotspots
    selected.sort(
        key=lambda item: (-item.integration_score, -item.hub_pressure, item.module)
    )
    return tuple(selected[: max(0, top)])
