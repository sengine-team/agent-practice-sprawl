from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.checks.design_sources import (
    arch_history_source,
    history_source,
)
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.inspect.arch_history import (
    HISTORY_NOTE_KEY,
    crossings,
    divergent_files,
    history_counts,
    pair_cochanges,
    unstable_interfaces,
)
from agent_practice_sprawl.readers.graph import FileEdge
from agent_practice_sprawl.readers.history import commit_file_sets
from agent_practice_sprawl.records import SourceResult
from test_history import CFG, commit

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def edges(imported: str, importers: list[str]) -> list[FileEdge]:
    return [FileEdge(importer, imported) for importer in importers]


def together(files: list[str], times: int) -> list[frozenset[str]]:
    return [frozenset(files)] * times


def users(count: int) -> list[str]:
    return [f"u{n}.py" for n in range(count)]


def test_pair_cochanges_pairs_sorted() -> None:
    commits = [frozenset({"b.py", "a.py"}), frozenset({"a.py", "b.py", "c.py"})]
    counts = pair_cochanges(commits)
    assert counts[("a.py", "b.py")] == 2
    assert counts[("a.py", "c.py")] == 1


def test_unstable_interface_thresholds() -> None:
    # 11 dependents all coupled 3 times: flagged.
    hub = "core.py"
    deps = users(11)
    commits = [c for u in deps for c in together([hub, u], 3)]
    counts = pair_cochanges(commits)
    assert unstable_interfaces(edges(hub, deps), counts) == [hub]
    # Exactly 10 dependents: not flagged.
    assert unstable_interfaces(edges(hub, deps[:10]), counts) == []
    # 11 dependents but one coupled only twice: 10 coupled is not over 10.
    weak = [c for u in deps[:10] for c in together([hub, u], 3)]
    weak += together([hub, deps[10]], 2)
    assert unstable_interfaces(edges(hub, deps), pair_cochanges(weak)) == []


def test_crossing_needs_both_sides() -> None:
    hub = "mid.py"
    above, below = users(5), [f"d{n}.py" for n in range(5)]
    both = edges(hub, above) + [FileEdge(hub, d) for d in below]
    commits = [c for o in [*above, *below] for c in together([hub, o], 3)]
    counts = pair_cochanges(commits)
    assert crossings(both, counts) == [hub]
    only_in = edges(hub, above)
    assert crossings(only_in, counts) == []
    four_out = edges(hub, above) + [FileEdge(hub, d) for d in below[:4]]
    assert crossings(four_out, counts) == []
    # Edges whose pair changed together only twice do not count.
    thin = pair_cochanges([c for o in above for c in together([hub, o], 3)])
    assert crossings(both, thin) == []


def test_divergent_three_clusters() -> None:
    commits: list[frozenset[str]] = []
    for name in ("a", "b", "c"):
        commits += together(["hub.py", f"{name}.py"], 2)
    assert divergent_files(commits) == ["hub.py"]
    assert divergent_files(commits[:4]) == []
    singles = [frozenset({"hub.py", f"s{n}.py"}) for n in range(6)]
    assert divergent_files(singles) == []


def test_short_history_skips(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = git_repo({"a/x.py": "x\n"})
    for index in range(5):
        commit(root, {"a/x.py": f"{index}\n"}, f"c{index}")
    shared = SharedInputs(files=["a/x.py"], test_files=[])
    history_source(root, CFG, shared)
    assert shared.commits is None
    result = arch_history_source(root, CFG, shared)
    assert isinstance(result, SourceResult)
    assert result.counts == {}
    assert result.skipped == (
        "arch-unstable-interface",
        "arch-crossing",
        "arch-divergent",
    )
    assert HISTORY_NOTE_KEY in result.extra


def test_history_counts_use_source_files_only() -> None:
    commits = [
        c for n in ("a", "b", "c") for c in together(["hub.py", f"{n}.py", "t.lock"], 2)
    ]
    # The shared lock file would join all three groups if it counted.
    found = history_counts(commits, [], {"hub.py", "a.py", "b.py", "c.py"})
    assert found["arch-divergent"] == {"hub.py::<module>": 1}


def test_real_history_feeds_the_source(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({})
    for index in range(24):
        group = "abc"[index % 3]
        commit(
            root, {"a/hub.py": f"{index}\n", f"a/{group}.py": f"{index}\n"}, f"c{index}"
        )
    assert commit_file_sets(root) is not None
    shared = SharedInputs(
        files=["a/hub.py", "a/a.py", "a/b.py", "a/c.py"], test_files=[]
    )
    shared.commits = commit_file_sets(root)
    result = arch_history_source(root, CFG, shared)
    assert isinstance(result, SourceResult)
    assert result.counts["arch-divergent"] == {"a/hub.py::<module>": 1}
