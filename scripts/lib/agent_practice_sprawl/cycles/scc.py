"""Collapse file edges to module edges and find cycles with an iterative Tarjan SCC.

Any language's file edges fit, so one module graph covers them all. Edges
inside one module are dropped, so a self-loop cannot occur. The search keeps
its own stack, so a deep graph cannot hit Python's recursion limit.
"""

from __future__ import annotations

from collections import deque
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


def strongly_connected(
    graph: Mapping[str, Collection[str]],
) -> list[tuple[str, ...]]:
    """Every strongly connected component of two or more nodes, each sorted."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    found: list[tuple[str, ...]] = []

    def visit(node: str) -> None:
        index[node] = low[node] = len(index)
        stack.append(node)
        on_stack.add(node)

    for start in sorted(graph):
        if start in index:
            continue
        visit(start)
        work = [(start, _next(graph, start))]
        while work:
            node, targets = work[-1]
            for target in targets:
                if target not in index:
                    visit(target)
                    work.append((target, _next(graph, target)))
                    break
                if target in on_stack:
                    low[node] = min(low[node], index[target])
            else:
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[node])
                if low[node] == index[node]:
                    members: list[str] = []
                    while True:
                        member = stack.pop()
                        on_stack.discard(member)
                        members.append(member)
                        if member == node:
                            break
                    if len(members) > 1:
                        found.append(tuple(sorted(members)))
    return sorted(found)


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
        for target in sorted(graph.get(node, ())):
            if target not in inside:
                continue
            if target == start:
                path = [node]
                while path[-1] != start:
                    path.append(came_from[path[-1]])
                return [*reversed(path), start]
            if target not in came_from:
                came_from[target] = node
                queue.append(target)
    return [start]
