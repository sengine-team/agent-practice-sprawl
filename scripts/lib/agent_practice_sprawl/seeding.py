"""Seed baseline sections and modules that have never been judged.

``check`` and ``update`` call ``seed_baseline`` before comparing, so a newly
registered section or a newly configured module starts from what it measures
now instead of reporting every item as new (Rulings X and Y). A baseline
seeded under an older ``graph.GRAPH_RULE`` has its graph-derived sections
re-seeded, so an upgrade that makes more imports visible does not fail on
each of them (Ruling D1-a).
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.architecture import PAIR_CALLERS_KEY, VERSION_PAIR
from agent_practice_sprawl.baseline import (
    BOUNDARY_RULE,
    ID_SEP,
    Baseline,
    Entry,
    Seen,
)
from agent_practice_sprawl.config import CHARTERLESS_MODULES, is_residual_pair
from agent_practice_sprawl.duplication import PAIR_SEP
from agent_practice_sprawl.edgecheck.findings import EDGE_SECTION, EDGE_SECTION_FULL
from agent_practice_sprawl.exceptions import SECTION as EXCEPTION_SECTION
from agent_practice_sprawl.findings import Finding, judged_sections
from agent_practice_sprawl.graph import GRAPH_RULE
from agent_practice_sprawl.jsonshape import is_map
from agent_practice_sprawl.lines import module_of
from agent_practice_sprawl.scope_findings import first_check_detail
from agent_practice_sprawl.scope_measure import (
    CLUSTER_SECTION,
    CLUSTERS_NAME,
    COCHANGE_SECTION,
    CONSUMER_SECTION,
    PREFIX_SECTION,
    SCOPE_SECTIONS,
    module_id,
)

if TYPE_CHECKING:
    import datetime
    from collections.abc import Mapping

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.records import Measurement

MODULE_SECTIONS: Final = frozenset({*SCOPE_SECTIONS, COCHANGE_SECTION})
GRAPH_SECTIONS: Final = frozenset(
    {"edges", CONSUMER_SECTION, CLUSTER_SECTION, PREFIX_SECTION}
)
"""Sections whose values come from the Python import graph."""


def _entries(ids: Mapping[str, int]) -> dict[str, Entry]:
    return {ident: Entry(value) for ident, value in ids.items()}


def _belongs(section: str, ident: str, module: str, cfg: Config) -> bool:
    """True when a module scope identity is about ``module``."""
    if section == COCHANGE_SECTION:
        paths = ident.split(PAIR_SEP)
        return any(module_of(cfg, path) == module for path in paths)
    return ident.partition(ID_SEP)[0] == module


def _new_modules(b: Baseline, m: Measurement, cfg: Config) -> list[str]:
    """Scoped modules measured now with no ``<module>::clusters`` in ``b``."""
    known = b.sections.get(CLUSTER_SECTION)
    if known is None or CLUSTER_SECTION not in judged_sections(m):
        return []
    measured = m.counts.get(CLUSTER_SECTION, {})
    return [
        module.name
        for module in cfg.modules
        if module.name not in CHARTERLESS_MODULES
        and module_id(module.name, CLUSTERS_NAME) in measured
        and module_id(module.name, CLUSTERS_NAME) not in known
    ]


def _reseeded(
    old: Mapping[str, Entry], measured: Mapping[str, int]
) -> dict[str, Entry]:
    """Current values, keeping the reason and date of entries still measured."""
    result: dict[str, Entry] = {}
    for ident, value in measured.items():
        entry = old.get(ident)
        if entry is None:
            result[ident] = Entry(value)
        else:
            result[ident] = replace(entry, value=value)
    return result


def _graph_upgrade(
    b: Baseline, m: Measurement, sections: dict[str, dict[str, Entry]]
) -> tuple[int, list[Finding]]:
    """Re-seed graph sections of a baseline from an older graph rule.

    Updates ``sections`` in place and returns the graph rule to store. While a
    stored graph section is not judged this run, nothing is re-seeded and the
    old rule is kept, so the next run tries again.
    """
    if b.graph_rule >= GRAPH_RULE:
        return b.graph_rule, []
    stored = sorted(GRAPH_SECTIONS & set(b.sections))
    if not set(stored) <= judged_sections(m):
        return b.graph_rule, []
    for section in stored:
        sections[section] = _reseeded(b.sections[section], m.counts.get(section, {}))
    if not stored:
        return GRAPH_RULE, []
    detail = (
        f"Python package detection changed (graph rule {b.graph_rule} -> "
        f"{GRAPH_RULE}); re-seeded {', '.join(stored)} from this run"
    )
    return GRAPH_RULE, [Finding("baseline", "graph", detail, "warn")]


FIRST_CHARTER: Final = "first run with a boundary charter"
"""Starts the detail of the warn ``_first_charter`` raises when it re-seeds."""

_BOUNDARY_SECTIONS: Final = (EDGE_SECTION, EDGE_SECTION_FULL)


def _first_charter(
    b: Baseline, m: Measurement, sections: dict[str, dict[str, Entry]]
) -> tuple[int, list[Finding]]:
    """Re-seed empty boundary sections left by a charterless run.

    Before ``BOUNDARY_RULE`` 1, a run with no boundary charter stored
    ``boundary-edges`` and ``boundary-edges-full`` empty, so the first
    charter's crossings all looked new. On the first run that judges a
    section, a stored empty section takes what is measured, with no reason or
    accepted date. Updates ``sections`` in place and returns the boundary
    rule to store; while a stored section is not judged, the old rule is
    kept, so the next run tries again.

    A legacy repo that had a charter and zero crossings stored the same
    empty section, so its first crossing after the upgrade is re-seeded
    rather than failed, once.
    """
    if b.boundary_rule >= BOUNDARY_RULE:
        return b.boundary_rule, []
    judged = judged_sections(m)
    findings: list[Finding] = []
    for section in _BOUNDARY_SECTIONS:
        measured = m.counts.get(section, {})
        if section not in judged or b.sections.get(section) != {} or not measured:
            continue
        sections[section] = _entries(measured)
        detail = (
            f"{FIRST_CHARTER}; re-seeded empty {section} "
            f"from this run ({len(measured)} entries)"
        )
        findings.append(Finding("baseline", section, detail, "warn"))
    stored = {s for s in _BOUNDARY_SECTIONS if s in b.sections}
    rule = BOUNDARY_RULE if stored <= judged else b.boundary_rule
    return rule, findings


def seed_baseline(
    b: Baseline, m: Measurement, cfg: Config
) -> tuple[Baseline, list[Finding]]:
    """Return ``b`` with unjudged sections and new modules seeded, and one warn each.

    A section judged now with no key at all in ``b`` takes every measured
    entry: ``baseline <section>: seeded section <section> (N entries)``;
    ``exceptions`` takes none. A
    module with no ``<module>::clusters`` entry is new: its module scope and
    co-change entries are seeded, so the ratchet finds nothing new in them:
    ``scope <module>: seeded new module <module>``, followed by the scope
    signals it shows now (``first_check_detail``), still only a warn. Once
    seeded, the module is not new and the normal ratchet applies. A baseline
    from an older graph rule has its graph sections re-seeded with one warn,
    ``baseline graph: ...``. An empty ``boundary-edges`` or ``boundary-edges-full``
    section stored before the first charter is re-seeded once, under ``BOUNDARY_RULE``, with one
    warn. Other entries already in ``b`` are kept as they
    are. Never mutates ``b``.
    """
    sections = dict(b.sections)
    graph_rule, findings = _graph_upgrade(b, m, sections)
    boundary_rule, reseeded = _first_charter(b, m, sections)
    findings += reseeded
    for section in sorted(judged_sections(m) - set(b.sections)):
        # Exceptions start empty, so each one fails until accepted (decision 53).
        ids = {
            ident: value
            for ident, value in m.counts.get(section, {}).items()
            if section != EXCEPTION_SECTION and not is_residual_pair(section, ident)
        }
        sections[section] = _entries(ids)
        detail = f"seeded section {section} ({len(ids)} entries)"
        findings.append(Finding("baseline", section, detail, "warn"))
    judged_scope = judged_sections(m) & MODULE_SECTIONS & set(b.sections)
    for name in _new_modules(b, m, cfg):
        for section in sorted(judged_scope):
            added = {
                ident: value
                for ident, value in m.counts.get(section, {}).items()
                if _belongs(section, ident, name, cfg)
            }
            sections[section] = {**_entries(added), **sections[section]}
        signals = first_check_detail(m, name)
        detail = f"seeded new module {name}"
        if signals is not None:
            detail = f"{detail}; scope signals on its first check: {signals}"
        findings.append(Finding("scope", name, detail, "warn"))
    seeded = replace(
        b, sections=sections, graph_rule=graph_rule, boundary_rule=boundary_rule
    )
    return seeded, findings


def record_first_seen(b: Baseline, m: Measurement, today: datetime.date) -> Baseline:
    """Return ``b`` with the live v2 pairs' first-seen records in step with ``m``.

    A pair measured now keeps its date and the lowest old-side caller count
    seen; a new one is first seen ``today``; a pair that is gone is dropped,
    so it starts again from today if it comes back. While its section is not
    judged, the records are kept as they are. Never mutates ``b``.
    """
    callers = m.extra.get(PAIR_CALLERS_KEY)
    if VERSION_PAIR not in judged_sections(m) or not is_map(callers):
        return b
    old = b.first_seen.get(VERSION_PAIR, {})
    records: dict[str, Seen] = {}
    for ident, value in callers.items():
        if (
            not isinstance(ident, str)
            or isinstance(value, bool)
            or not isinstance(value, int)
        ):
            continue
        before = old.get(ident)
        records[ident] = (
            Seen(today.isoformat(), value)
            if before is None
            else Seen(before.date, min(before.value, value))
        )
    return replace(b, first_seen={**b.first_seen, VERSION_PAIR: records})
