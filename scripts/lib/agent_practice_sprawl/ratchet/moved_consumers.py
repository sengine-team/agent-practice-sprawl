"""A renamed importer is not a new consumer (owner decision 50, problem 5).

Splitting a module gives some of its files a new module, by a move or in
agent-practice-sprawl.toml alone. Each module those files import would then see the new
module as a new consumer. A consumer ``<module>::<user>`` is known when one
of ``user``'s importers only changed module, into a module that did not
exist at the baseline's commit: its old module was a known
consumer, in the baseline or the old charter, and its old file imported
``module`` at the baseline's commit. A module a file starts to
import is still a new consumer.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, NamedTuple

from agent_practice_sprawl.baseline import ID_SEP, Entry
from agent_practice_sprawl.lines import module_of
from agent_practice_sprawl.ratchet.moved_edges import (
    edge_origins,
    imports_at,
    moved_importers,
)
from agent_practice_sprawl.readers.graph import EDGE_SEP
from agent_practice_sprawl.scope import CONSUMER_SECTION, module_id

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.ratchet.moves import Moves
    from agent_practice_sprawl.readers.gitcalls import Deadline


class Traced(NamedTuple):
    edges: dict[str, set[str]]
    """Old edge id -> the edge ids it became; see ``moved_edges.edge_origins``."""
    consumers: dict[str, set[str]]
    """Old consumer id -> the consumer ids it became; see ``consumer_origins``."""


class Renamed(NamedTuple):
    importer: str
    was: str
    now: str
    target: str
    """The imported module, the same then and now."""


def renamed_importers(
    moves: Moves, cfg: Config, importers: Mapping[str, Sequence[str]]
) -> list[Renamed]:
    """Each importer now in a module new since the baseline's commit, by a
    move or by the config, while the imported file's module stayed the same.
    A file that joins a module that already existed makes it a new consumer."""
    found: list[Renamed] = []
    for ident, files in importers.items():
        path = ident.rpartition(EDGE_SEP)[2]
        target = module_of(cfg, path)
        if moves.old_module(path) != target:
            continue
        for importer in files:
            was, now = moves.old_module(importer), module_of(cfg, importer)
            if was != now and moves.is_new_module(now):
                found.append(Renamed(importer, was, now, target))
    return found


def consumer_origins(
    moves: Moves,
    renamed: Iterable[Renamed],
    imported: Mapping[str, Collection[str]],
) -> dict[str, set[str]]:
    """Map each old consumer id to the consumer ids it became.

    ``renamed`` comes from ``renamed_importers``, and ``imported`` maps an
    old file to the old paths it imported at the baseline's commit. An
    importer whose module changed is traced from
    ``<module>::<old module>`` when its old module was another module and its
    old file imported any file of ``module`` then.
    """
    origins: dict[str, set[str]] = {}
    for item in renamed:
        old = imported.get(moves.old_path(item.importer), ())
        if item.was != item.target and any(
            module_of(moves.before, path) == item.target for path in old
        ):
            new = module_id(item.target, item.now)
            origins.setdefault(module_id(item.target, item.was), set()).add(new)
    return origins


def _listed(before: Config, ident: str) -> bool:
    """True when ``before``'s charter of the id's module lists its consumer."""
    target, _sep, user = ident.partition(ID_SEP)
    listed = (m.consumers or () for m in before.modules if m.name == target)
    return user in next(listed, ())


def with_consumers(
    b: Baseline, origins: Mapping[str, Collection[str]], before: Config
) -> Baseline:
    """``b`` with each consumer id a known old consumer became.

    An old consumer is known when ``b`` holds it or ``before``, the config at
    the baseline's commit, lists it in a charter. ``b`` is unchanged when its
    consumer section was never judged, so seeding still takes every entry.
    """
    held = b.sections.get(CONSUMER_SECTION)
    if held is None:
        return b
    added = {
        new: Entry(1)
        for old, ids in origins.items()
        if old in held or _listed(before, old)
        for new in ids
        if new not in held
    }
    return replace(b, sections={**b.sections, CONSUMER_SECTION: {**held, **added}})


def trace(
    root: Path,
    moves: Moves,
    cfg: Config,
    importers: Mapping[str, Sequence[str]],
    deadline: Deadline,
) -> Traced:
    """Trace edges and consumers, reading the old imports in one git pass."""
    renamed = renamed_importers(moves, cfg, importers)
    old_files = moved_importers(moves, importers) | {
        moves.old_path(item.importer) for item in renamed
    }
    if not old_files:
        return Traced({}, {})
    imported = imports_at(root, moves.commit, old_files, deadline)
    return Traced(
        edge_origins(moves, importers, imported),
        consumer_origins(moves, renamed, imported),
    )
