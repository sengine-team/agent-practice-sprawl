"""Groups of files in a module that share a name prefix."""

from __future__ import annotations

from collections import defaultdict
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Collection

    from agent_practice_sprawl.readers.graph import FileEdge
PREFIX_MIN_FILES: Final = 3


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
