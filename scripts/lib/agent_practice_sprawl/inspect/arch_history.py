"""Sections ``arch-unstable-interface``, ``arch-crossing`` and ``arch-divergent``.

Three smells from the import graph plus git history. Plan 3's commit file sets
are read once per run and reused (``sources.history_source``); no history of
its own is walked. All three are warnings by default.

An edge ``importer -> imported`` is *coupled* when the two files changed in the
same commit more than ``MIN_COCHANGE`` times.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.readers.functions import MODULE_SCOPE

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from agent_practice_sprawl.readers.graph import FileEdge

UNSTABLE: Final = "arch-unstable-interface"
CROSSING: Final = "arch-crossing"
DIVERGENT: Final = "arch-divergent"
HISTORY_SECTIONS: Final = (UNSTABLE, CROSSING, DIVERGENT)
HISTORY_NOTE_KEY: Final = "arch-history-note"
HISTORY_SKIPPED: Final = (
    "architecture history smells skipped: shallow clone, fewer than 20 commits, "
    "or git unavailable"
)
MIN_COCHANGE: Final = 2
"""A pair is coupled when it changed together more than this many times."""
MIN_DEPENDENTS: Final = 10
MIN_FAN: Final = 4
MIN_CLUSTERS: Final = 3
MIN_CLUSTER_COMMITS: Final = 2

type Pair = tuple[str, str]


def pair_cochanges(commits: Iterable[frozenset[str]]) -> dict[Pair, int]:
    """Count the commits each pair of files shares; pairs are in sorted order."""
    counts: Counter[Pair] = Counter()
    for commit in commits:
        counts.update(combinations(sorted(commit), 2))
    return dict(counts)


def _coupled(counts: dict[Pair, int], first: str, second: str) -> bool:
    key = (first, second) if first < second else (second, first)
    return counts.get(key, 0) > MIN_COCHANGE


def _neighbours(
    edges: Iterable[FileEdge],
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Return ``(dependents, dependencies)`` per file, leaving out self edges."""
    dependents: dict[str, set[str]] = defaultdict(set)
    dependencies: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        if edge.importer != edge.imported:
            dependents[edge.imported].add(edge.importer)
            dependencies[edge.importer].add(edge.imported)
    return dependents, dependencies


def unstable_interfaces(
    edges: Iterable[FileEdge], counts: dict[Pair, int]
) -> list[str]:
    """Files with over 10 dependents, over 10 of which changed with the file over 2 times."""
    dependents, _ = _neighbours(edges)
    return sorted(
        path
        for path, users in dependents.items()
        if len(users) > MIN_DEPENDENTS
        and sum(_coupled(counts, path, user) for user in users) > MIN_DEPENDENTS
    )


def crossings(edges: Iterable[FileEdge], counts: dict[Pair, int]) -> list[str]:
    """Files with over 4 coupled dependents and over 4 coupled dependencies."""
    dependents, dependencies = _neighbours(edges)
    found: list[str] = []
    for path in sorted(dependents.keys() & dependencies.keys()):
        fan_in = sum(_coupled(counts, path, other) for other in dependents[path])
        fan_out = sum(_coupled(counts, path, other) for other in dependencies[path])
        if fan_in > MIN_FAN and fan_out > MIN_FAN:
            found.append(path)
    return found


def _components(
    commit_ids: Sequence[int], files_of: Sequence[frozenset[str]]
) -> list[int]:
    """Sizes of the groups of commits joined by sharing a file."""
    parent = {cid: cid for cid in commit_ids}

    def find(item: int) -> int:
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    owner: dict[str, int] = {}
    for cid in commit_ids:
        for other in files_of[cid]:
            first = owner.setdefault(other, cid)
            parent[find(cid)] = find(first)
    return list(Counter(find(cid) for cid in commit_ids).values())


def divergent_files(
    commits: Sequence[frozenset[str]], min_clusters: int = MIN_CLUSTERS
) -> list[str]:
    """Files whose commits fall into ``min_clusters`` or more separate groups.

    Two commits of a file are joined when they share another file. A group
    counts only with at least 2 commits.
    """
    by_file: dict[str, list[int]] = defaultdict(list)
    for index, commit in enumerate(commits):
        for path in commit:
            by_file[path].append(index)
    found: list[str] = []
    for path, ids in sorted(by_file.items()):
        if len(ids) < min_clusters * MIN_CLUSTER_COMMITS:
            continue
        others = [commits[i] - {path} for i in ids]
        sizes = _components(range(len(others)), others)
        if sum(size >= MIN_CLUSTER_COMMITS for size in sizes) >= min_clusters:
            found.append(path)
    return found


def history_counts(
    commits: Sequence[frozenset[str]], edges: Sequence[FileEdge], files: Collection[str]
) -> dict[str, dict[str, int]]:
    """The three sections' counts, from source files only."""
    keep = set(files)
    own = [c & keep for c in commits]
    own = [c for c in own if c]
    kept = [e for e in edges if e.importer in keep and e.imported in keep]
    counts = pair_cochanges(own)
    found = {
        UNSTABLE: unstable_interfaces(kept, counts),
        CROSSING: crossings(kept, counts),
        DIVERGENT: divergent_files(own),
    }
    return {
        section: {f"{path}{ID_SEP}{MODULE_SCOPE}": 1 for path in paths}
        for section, paths in found.items()
    }


def history_detail(section: str) -> str | None:
    """The finding detail for one of the three sections, else ``None``."""
    details = {
        UNSTABLE: "over 10 files import it and change with it; narrow or stabilise the interface",
        CROSSING: "many files depend on it and it depends on many, all changing together; split it",
        DIVERGENT: "changes for 3 or more unrelated reasons; split it by reason",
    }
    return details.get(section)
