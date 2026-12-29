"""Tests for the iterative Tarjan SCC over module edges (plan 2026-12-18 unit U5)."""

from __future__ import annotations

from agent_practice_sprawl.cycles.scc import (
    module_graph,
    shortest_cycle,
    strongly_connected,
)
from agent_practice_sprawl.readers.graph import FileEdge


def _owner(path: str) -> str:
    return path.split("/", 1)[0]


def test_acyclic_graph_has_no_cycle() -> None:
    assert strongly_connected({"a": {"b"}, "b": {"c"}, "c": set()}) == []


def test_two_module_cycle() -> None:
    assert strongly_connected({"a": {"b"}, "b": {"a"}}) == [("a", "b")]


def test_two_separate_cycles() -> None:
    graph = {"a": {"b"}, "b": {"a"}, "c": {"d"}, "d": {"c"}, "e": {"a"}}
    assert strongly_connected(graph) == [("a", "b"), ("c", "d")]


def test_cycle_through_three_languages() -> None:
    edges = [
        FileEdge("py/app.py", "ts/ui.ts"),
        FileEdge("ts/ui.ts", "sh/run.sh"),
        FileEdge("sh/run.sh", "py/app.py"),
    ]
    graph = module_graph(edges, _owner)
    assert strongly_connected(graph) == [("py", "sh", "ts")]


def test_long_chain_does_not_hit_the_recursion_limit() -> None:
    size = 10_000
    graph = {f"m{i}": {f"m{i + 1}"} for i in range(size)}
    graph[f"m{size}"] = {"m0"}
    found = strongly_connected(graph)
    assert len(found) == 1
    assert len(found[0]) == size + 1


def test_same_module_edges_are_dropped() -> None:
    edges = [FileEdge("a/x.py", "a/y.py"), FileEdge("a/y.py", "a/x.py")]
    assert module_graph(edges, _owner) == {}


def test_skipped_modules_are_left_out() -> None:
    edges = [FileEdge("a/x.py", "tests/t.py"), FileEdge("tests/t.py", "a/x.py")]
    assert module_graph(edges, _owner, frozenset({"tests"})) == {}


def test_module_graph_keeps_the_first_file_pair_per_hop() -> None:
    edges = [FileEdge("a/z.py", "b/y.py"), FileEdge("a/x.py", "b/y.py")]
    assert module_graph(edges, _owner) == {"a": {"b": FileEdge("a/x.py", "b/y.py")}}


def test_shortest_cycle_starts_at_the_first_module() -> None:
    graph = {"a": {"b", "c"}, "b": {"a"}, "c": {"b"}}
    assert shortest_cycle(graph, ("a", "b", "c")) == ["a", "b", "a"]
