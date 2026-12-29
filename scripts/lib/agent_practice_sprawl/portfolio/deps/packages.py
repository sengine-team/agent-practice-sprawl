"""Find modules inside one repo that could become their own package.

A package candidate is a module that imports no other module of the app,
has 2 or more consumers, is stable (instability ``Ce/(Ca+Ce)`` at most 0.3
and lower than each consumer's), and has tests that import it and no other
app module. The functions read a plain folder, such as one repo's folder in
the portfolio farm, so they never need git. The 4-snapshot streak is the
weekly command's job.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.lines import UNASSIGNED, module_of
from agent_practice_sprawl.portfolio.deps.edges import (
    all_edges,
    is_excluded,
    is_test_file,
)
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.scope import module_consumers

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.graph import FileEdge

MIN_CONSUMERS: Final = 2
MAX_INSTABILITY: Final = 0.3


@dataclass(frozen=True)
class Candidate:
    """A module that meets every package rule, with the evidence for it."""

    module: str
    instability: float
    consumers: tuple[tuple[str, float], ...]
    """Each consumer module and its instability, sorted by name."""
    tests: tuple[str, ...]
    """The test files that import this module and no other app module."""


def _source_edges(edges: Iterable[FileEdge], cfg: Config) -> list[FileEdge]:
    return [
        e
        for e in edges
        if not is_test_file(e.importer, cfg)
        and not is_test_file(e.imported, cfg)
        and not is_excluded(e.importer, cfg)
        and not is_excluded(e.imported, cfg)
    ]


def module_graph(edges: Iterable[FileEdge], cfg: Config) -> dict[str, set[str]]:
    """Map each module to the other modules it imports.

    Every configured module is a key, and so is ``unassigned`` when an edge
    touches it. Edges inside one module and edges at generated or vendored
    files are left out.
    """
    graph: dict[str, set[str]] = {module.name: set() for module in cfg.modules}
    for e in edges:
        if is_excluded(e.importer, cfg) or is_excluded(e.imported, cfg):
            continue
        source = module_of(cfg, e.importer)
        target = module_of(cfg, e.imported)
        graph.setdefault(source, set())
        graph.setdefault(target, set())
        if source != target:
            graph[source].add(target)
    return graph


def instability(graph: Mapping[str, Collection[str]], module: str) -> float:
    """Return ``Ce/(Ca+Ce)``: 0 when the module has no edges either way."""
    efferent = len(graph.get(module, ()))
    afferent = sum(
        1 for name, deps in graph.items() if name != module and module in deps
    )
    total = afferent + efferent
    return efferent / total if total else 0.0


def is_pure(graph: Mapping[str, Collection[str]], module: str) -> bool:
    """True when the module imports no other module of the app."""
    return not graph.get(module)


def stable_enough(
    graph: Mapping[str, Collection[str]], module: str, consumers: Iterable[str]
) -> bool:
    """True when instability is at most 0.3 and below each consumer's."""
    own = instability(graph, module)
    return own <= MAX_INSTABILITY and all(
        own < instability(graph, name) for name in consumers
    )


def own_tests(edges: Iterable[FileEdge], cfg: Config, module: str) -> tuple[str, ...]:
    """Return the test files that import ``module`` and no other app module.

    Imports of ``unassigned`` files are ignored: a test of ``app.util`` may
    also load the package's ``__init__.py``.
    """
    imported: dict[str, set[str]] = {}
    for e in edges:
        if is_test_file(e.importer, cfg) and not is_test_file(e.imported, cfg):
            imported.setdefault(e.importer, set()).add(module_of(cfg, e.imported))
    return tuple(
        sorted(
            path for path, mods in imported.items() if mods - {UNASSIGNED} == {module}
        )
    )


def has_own_tests(root: Path, cfg: Config, module: str) -> bool | ToolResult:
    """True when some test file imports ``module`` and no other app module."""
    edges = all_edges(root, cfg)
    if isinstance(edges, ToolResult):
        return edges
    return bool(own_tests(edges, cfg, module))


def _candidate(
    graph: Mapping[str, Collection[str]],
    edges: list[FileEdge],
    cfg: Config,
    module: str,
) -> Candidate | None:
    if not is_pure(graph, module):
        return None
    users = module_consumers(module, _source_edges(edges, cfg), cfg)
    if len(users) < MIN_CONSUMERS or not stable_enough(graph, module, users):
        return None
    tests = own_tests(edges, cfg, module)
    if not tests:
        return None
    return Candidate(
        module=module,
        instability=instability(graph, module),
        consumers=tuple((name, instability(graph, name)) for name in sorted(users)),
        tests=tests,
    )


def package_candidates(root: Path, cfg: Config) -> list[Candidate] | ToolResult:
    """Return the modules under ``root`` that meet every package rule.

    ``root`` is a folder of one repo's files at ``HEAD``; ``cfg`` is that
    repo's ``agent-practice-sprawl.toml``. A failed graph tool comes back as its ``ToolResult``.
    """
    edges = all_edges(root, cfg)
    if isinstance(edges, ToolResult):
        return edges
    graph = module_graph(_source_edges(edges, cfg), cfg)
    found = (_candidate(graph, edges, cfg, m.name) for m in cfg.modules)
    return [c for c in found if c is not None]
