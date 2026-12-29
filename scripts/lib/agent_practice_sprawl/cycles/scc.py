"""Collapse file edges to module edges and find cycles with an iterative Tarjan SCC.

Any language's file edges fit, so one module graph covers them all. Edges
inside one module are dropped, so a self-loop cannot occur. The search keeps
its own stack, so a deep graph cannot hit Python's recursion limit.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Iterator, Mapping


class FileEdge(Protocol):
    """One file importing another, as ``graph.FileEdge`` gives it.

    A local Protocol, so ``cycles`` does not become a consumer of ``readers``.
    """

    @property
    def importer(self) -> str: ...
    @property
    def imported(self) -> str: ...


ModuleGraph = dict[str, dict[str, FileEdge]]


def module_graph(
    edges: Iterable[FileEdge],
    owner: Callable[[str], str],
    skip: Collection[str] = (),
) -> ModuleGraph:
    """Module to module edges, each with its first file pair in sorted order.

    Edges inside one module, and edges touching a module in ``skip``, are left out.
    """
    graph: ModuleGraph = {}
    for edge in sorted(edges, key=lambda e: (e.importer, e.imported)):
        source, target = owner(edge.importer), owner(edge.imported)
        if source == target or source in skip or target in skip:
            continue
        graph.setdefault(source, {}).setdefault(target, edge)
    return graph


def _next(graph: Mapping[str, Collection[str]], node: str) -> Iterator[str]:
    return iter(sorted(graph.get(node, ())))


@dataclass
class _Search:
    """The state of one Tarjan walk over ``graph``."""

    graph: Mapping[str, Collection[str]]
    index: dict[str, int] = field(default_factory=dict)
    low: dict[str, int] = field(default_factory=dict)
    stack: list[str] = field(default_factory=list)
    on_stack: set[str] = field(default_factory=set)

    def enter(self, node: str) -> tuple[str, Iterator[str]]:
        """Number ``node`` and return it with the targets still to follow."""
        self.index[node] = self.low[node] = len(self.index)
        self.stack.append(node)
        self.on_stack.add(node)
        return node, _next(self.graph, node)

    def next_new(self, node: str, targets: Iterator[str]) -> str | None:
        """The next target nobody entered; the entered ones lower ``node``."""
        for target in targets:
            if target not in self.index:
                return target
            if target in self.on_stack:
                self.low[node] = min(self.low[node], self.index[target])
        return None

    def close(self, node: str) -> tuple[str, ...]:
        """Take the component ``node`` is the root of off the stack."""
        members = [self.stack.pop()]
        while members[-1] != node:
            members.append(self.stack.pop())
        self.on_stack.difference_update(members)
        return tuple(sorted(members))

    def walk(self, start: str) -> Iterator[tuple[str, ...]]:
        """Every component reached from ``start``."""
        work = [self.enter(start)]
        while work:
            node, targets = work[-1]
            if (target := self.next_new(node, targets)) is not None:
                work.append(self.enter(target))
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                self.low[parent] = min(self.low[parent], self.low[node])
            if self.low[node] == self.index[node]:
                yield self.close(node)


def strongly_connected(
    graph: Mapping[str, Collection[str]],
) -> list[tuple[str, ...]]:
    """Every strongly connected component of two or more nodes, each sorted."""
    search = _Search(graph)
    return sorted(
        members
        for start in sorted(graph)
        if start not in search.index
        for members in search.walk(start)
        if len(members) > 1
    )


def shortest_cycle(
    graph: Mapping[str, Collection[str]], members: tuple[str, ...]
) -> list[str]:
    """A shortest closed path from ``members[0]`` back to itself, inside the SCC."""
    inside = set(members)
    start = members[0]
    came_from: dict[str, str] = {}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        targets = [t for t in sorted(graph.get(node, ())) if t in inside]
        if start in targets:
            return [*_path_to(node, start, came_from), start]
        for target in targets:
            if target not in came_from:
                came_from[target] = node
                queue.append(target)
    return [start]


def _path_to(node: str, start: str, came_from: Mapping[str, str]) -> list[str]:
    path = [node]
    while path[-1] != start:
        path.append(came_from[path[-1]])
    return path[::-1]
