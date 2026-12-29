"""Fill the architecture sections from definitions, the scan and the graph.

``leftover_counts`` gives ``arch-version-pair`` (see ``version_pairs``),
``arch-dead-shim`` and ``arch-shim`` (see ``shim_modules``); ``arch_detail``
words their findings.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.inspect.apibreaks import API_BREAK
from agent_practice_sprawl.inspect.arch_history import history_detail
from agent_practice_sprawl.inspect.architecture import (
    DEAD_SHIM,
    PAIR_CALLERS_KEY,
    PAIR_NEW_KEY,
    SHIM,
    VERSION_PAIR,
    definitions,
)
from agent_practice_sprawl.inspect.literals import literal_detail
from agent_practice_sprawl.inspect.shim_modules import shims
from agent_practice_sprawl.inspect.structure import structure_detail
from agent_practice_sprawl.inspect.version_pairs import (
    live_pairs,
    mention_counts,
    pair_counts,
    version_pairs,
)
from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.readers.functions import MODULE_SCOPE
from agent_practice_sprawl.readers.tool_result import ToolResult

if TYPE_CHECKING:
    import datetime
    from collections.abc import Collection, Iterable, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.baseline import Seen
    from agent_practice_sprawl.inspect.shim_modules import Shim
    from agent_practice_sprawl.readers.graph import FileEdge
    from agent_practice_sprawl.readers.matches import Match


def shim_counts(found: Sequence[Shim]) -> dict[str, dict[str, int]]:
    """Sections ``arch-dead-shim`` (0 importers) and ``arch-shim`` (importer count)."""
    sections: dict[str, dict[str, int]] = {DEAD_SHIM: {}, SHIM: {}}
    for shim in found:
        ident = f"{shim.path}{ID_SEP}{MODULE_SCOPE}"
        if shim.importers == 0:
            sections[DEAD_SHIM][ident] = 1
        else:
            sections[SHIM][ident] = shim.importers or 0
    return sections


def arch_detail(
    section: str, ident: str, value: int, was: str, extra: Mapping[str, object]
) -> str | None:
    """The finding detail for an architecture section, else ``None``."""
    if section == VERSION_PAIR:
        newer = extra.get(PAIR_NEW_KEY)
        other = newer.get(ident) if is_object(newer) else None
        return (
            f"{value} callers still use the old copy (baseline {was}); "
            f"the newer copy is {other}; move the callers and delete the old one"
        )
    if section == API_BREAK:
        return f"public API break {ident}; keep the old name working or bump the major version"
    if section == DEAD_SHIM:
        return "shim or re-export module with no importers; delete it"
    if section == SHIM:
        return f"shim with {value} importers (baseline {was}); point them at the real module"
    return (
        structure_detail(section, value, was)
        or literal_detail(section, ident, value, was)
        or history_detail(section)
    )


@dataclass(frozen=True)
class ArchInputs:
    """What the architecture source reads from the shared inputs."""

    files: Sequence[str]
    edges: Sequence[FileEdge]
    matches: Sequence[Match]
    graphed: Collection[str]
    """The files the import graph read."""
    tests: Collection[str]


def _read(root: Path, paths: Iterable[str]) -> dict[str, str]:
    return {
        path: (root / path).read_text(encoding="utf-8", errors="replace")
        for path in paths
    }


def leftover_counts(
    root: Path, inputs: ArchInputs, seen: Mapping[str, Seen], today: datetime.date
) -> tuple[dict[str, dict[str, int]], dict[str, object]] | ToolResult:
    """The three leftover sections, plus every live pair in the extras.

    Only definitions that are in a pair have their callers looked up, by
    reading their files and those files' importers.
    """
    defs = definitions(root, list(inputs.files), root.resolve().name)
    if isinstance(defs, ToolResult):
        return defs
    pairs = version_pairs(defs, list(inputs.files))
    named = {
        ident for pair in pairs for ident in pair if not ident.endswith(MODULE_SCOPE)
    }
    homes = {ident.partition(ID_SEP)[0] for ident in named}
    readers = {e.importer for e in inputs.edges if e.imported in homes}
    wanted = (homes | readers) & set(inputs.files)
    names = {ident.partition(ID_SEP)[2] for ident in named}
    mentions = mention_counts(_read(root, sorted(wanted)), names)
    live = live_pairs(pairs, inputs.edges, mentions=mentions, tests=inputs.tests)
    found = shims(inputs.matches, inputs.edges, inputs.files, graphed=inputs.graphed)
    counts = {VERSION_PAIR: pair_counts(live, seen, today), **shim_counts(found)}
    extra: dict[str, object] = {
        PAIR_CALLERS_KEY: {pair.old: pair.old_callers for pair in live},
        PAIR_NEW_KEY: {pair.old: pair.new for pair in live},
    }
    return counts, extra


def first_seen_changes(
    head: Mapping[str, Mapping[str, Seen]], now: Mapping[str, Mapping[str, Seen]]
) -> list[tuple[str, str, str]]:
    """``(identity, before, after)`` for each first-seen record in ``head``
    that is removed, dated later or valued higher in ``now``.

    Each one restarts or slows a pair's 30 days, so ``config_changes`` warns.
    """
    changes: list[tuple[str, str, str]] = []
    for section, ids in head.items():
        for ident, old in ids.items():
            new = now.get(section, {}).get(ident)
            if new is None or new.date > old.date or new.value > old.value:
                after = "none" if new is None else f"{new.date}/{new.value}"
                where = f"first_seen:{section}/{ident}"
                changes.append((where, f"{old.date}/{old.value}", after))
    return changes
