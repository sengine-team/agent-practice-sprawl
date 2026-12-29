"""Carry baseline entries across renamed paths and split files.

Every ratcheted identity starts with ``path::name`` and may add a sub-key
after ``#``. Clone ids ``a <> b`` and edge ids ``x -> y : path`` hold paths in
other places; ``follow_moves`` rewrites those paths too.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP, Baseline, Entry
from agent_practice_sprawl.checks import ALL_IDS_PREFIX
from agent_practice_sprawl.config import BOUNDARY_EDGE_SECTIONS
from agent_practice_sprawl.duplication import PAIR_SEP, pair_id
from agent_practice_sprawl.findings import judged_sections
from agent_practice_sprawl.graph import EDGE_ARROW, EDGE_SEP
from agent_practice_sprawl.jsonshape import strings
from agent_practice_sprawl.ratchet.update import copy
from agent_practice_sprawl.scope_measure import SCOPE_SECTIONS
from agent_practice_sprawl.smells import smell_of
from agent_practice_sprawl.smells_combine import PRESENT_KEY

if TYPE_CHECKING:
    from collections.abc import Mapping, Set

    from agent_practice_sprawl.records import Measurement
ARCH_PREFIX: Final = "arch-"


def _is_edge(ident: str) -> bool:
    return EDGE_ARROW in ident and EDGE_SEP in ident


def _rename_id(ident: str, renames: Mapping[str, str]) -> str:
    """Rewrite every whole path in an identity through ``renames``."""
    if PAIR_SEP in ident:
        first, second = ident.split(PAIR_SEP, 1)
        return pair_id(renames.get(first, first), renames.get(second, second))
    if _is_edge(ident):
        modules, path = ident.rsplit(EDGE_SEP, 1)
        return f"{modules}{EDGE_SEP}{renames.get(path, path)}"
    path, sep, rest = ident.partition(ID_SEP)
    return f"{renames.get(path, path)}{sep}{rest}" if sep else ident


def _name_key(ident: str) -> tuple[str, str] | None:
    """Return ``(name, sub-key)`` for a ``path::name[#sub]`` identity."""
    if PAIR_SEP in ident or _is_edge(ident):
        return None
    _path, sep, rest = ident.partition(ID_SEP)
    if not sep:
        return None
    name, _hash, sub = rest.partition("#")
    return name, sub


def _carry_over(
    ids: dict[str, Entry], measured: Mapping[str, int], present: set[str]
) -> dict[str, Entry]:
    """Move each vanished entry to the one new identity with its name and sub-key.

    An identity still in ``present`` has not vanished; it only fell below the
    section's threshold, so its entry stays for ``improve`` to drop.
    """
    new_ids = [ident for ident in measured if ident not in ids]
    claims: dict[str, list[str]] = {}
    for ident, entry in ids.items():
        key = _name_key(ident)
        if ident in measured or ident in present or key is None:
            continue
        found = [
            new
            for new in new_ids
            if _name_key(new) == key and measured[new] <= entry.value
        ]
        if len(found) == 1:
            claims.setdefault(found[0], []).append(ident)
    result = dict(ids)
    for new, olds in claims.items():
        if len(olds) == 1:
            result[new] = result.pop(olds[0])
    return result


def _present(section: str, ids: Mapping[str, Entry], m: Measurement) -> set[str]:
    """Identities of ``section`` that still exist, so they are not carried over.

    A smell identity exists while its file (``<module>``) or its function
    does, whatever its ``#2`` suffix: ``extra[PRESENT_KEY]`` lists them.
    Other sections list theirs in ``extra["all_ids:<section>"]``.
    """
    if smell_of(section) is None:
        return set(strings(m.extra.get(f"{ALL_IDS_PREFIX}{section}")))
    alive = set(strings(m.extra.get(PRESENT_KEY)))
    return {ident for ident in ids if ident.partition("#")[0] in alive}


def _moved_ids(
    ids: Mapping[str, Entry],
    renames: Mapping[str, str],
    origins: Mapping[str, Set[str]] | None,
) -> dict[str, Entry]:
    """Rename each identity's paths, and copy a traced edge to each id it became.

    When two ids land on the same id, keep the higher value. On a tie,
    prefer the entry already recorded under that id.
    """
    moved: dict[str, Entry] = {}
    for ident, entry in ids.items():
        traced = () if origins is None else origins.get(ident, ())
        for new in {_rename_id(ident, renames), *traced}:
            previous = moved.get(new)
            if (
                previous is None
                or entry.value > previous.value
                or (entry.value == previous.value and ident == new)
            ):
                moved[new] = replace(entry)
    return moved


def follow_moves(
    b: Baseline,
    m: Measurement,
    renames: Mapping[str, str],
    *,
    traced: Mapping[str, Set[str]] | None = None,
) -> Baseline:
    """Carry entries across renamed paths and split files. Never mutates ``b``.

    First every path in every identity goes through ``renames``. ``traced``
    maps an old edge id to the edge ids it became through moves, modules
    included (``moved_consumers.trace``); its entry is copied to each.
    Then, in each judged section, a vanished ``path::name[#sub]`` entry moves
    to the single new identity with the same name and sub-key and an equal
    or lower value.
    An identity the source still saw below its threshold (listed in
    ``extra["all_ids:<section>"]``) has not vanished and is not carried over.
    A smell identity has not vanished while its file or function still
    exists (``smells_combine.PRESENT_KEY``), so a smell fixed in one file
    never hides a new one in another. ``arch-*`` entries follow renames only:
    their names repeat, such as ``<module>``, so one gone would hide a new one.
    First-seen records follow the renamed paths and keep their dates.
    The module scope sections are copied as they are; co-change pairs follow
    renames like clone pairs.
    """
    judged = judged_sections(m)
    sections: dict[str, dict[str, Entry]] = {}
    for section, ids in copy(b).items():
        if section in SCOPE_SECTIONS or section in BOUNDARY_EDGE_SECTIONS:
            # ``<module>::<name>``: a module name, not a path. Never renamed
            # or carried, or ``svc::network`` would hide a new ``web::network``.
            sections[section] = ids
            continue
        moved = _moved_ids(ids, renames, traced if section == "edges" else None)
        if section in judged and not section.startswith(ARCH_PREFIX):
            present = _present(section, moved, m)
            moved = _carry_over(moved, m.counts.get(section, {}), present)
        sections[section] = moved
    first_seen = {
        section: {_rename_id(ident, renames): seen for ident, seen in ids.items()}
        for section, ids in b.first_seen.items()
    }
    return replace(b, sections=sections, first_seen=first_seen)
