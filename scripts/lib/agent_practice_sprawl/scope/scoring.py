"""Score the scope signals of a module from this run's new findings."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.jsonshape import is_list, is_map
from agent_practice_sprawl.lines import module_of
from agent_practice_sprawl.readers.duplication import PAIR_SEP
from agent_practice_sprawl.scope.measurement import (
    CAPABILITY_SECTION,
    CLUSTER_RATIO_KEY,
    CLUSTER_RATIO_REASON_KEY,
    CLUSTER_SECTION,
    COCHANGE_SECTION,
    CONSUMER_SECTION,
    PREFIX_SECTION,
    SURFACE_SECTION,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.findings import Finding
    from agent_practice_sprawl.records import Measurement
CLUSTERS_LABEL: Final = "clusters"
# Section -> (label, points), in the order the detail lists them.
SIGNALS: Final[dict[str, tuple[str, int]]] = {
    CLUSTER_SECTION: (CLUSTERS_LABEL, 2),
    CAPABILITY_SECTION: ("capability", 2),
    CONSUMER_SECTION: ("consumer", 1),
    SURFACE_SECTION: ("public surface", 1),
    PREFIX_SECTION: ("prefix groups", 1),
    COCHANGE_SECTION: ("co-change", 1),
}


def ratio_modules(m: Measurement) -> set[str]:
    listed = m.extra.get(CLUSTER_RATIO_KEY)
    if not is_list(listed):
        return set()
    return {item for item in listed if isinstance(item, str)}


def _owners(f: Finding, cfg: Config) -> list[tuple[str, str | None]]:
    """The modules a finding scores for, each with the name that fired."""
    if f.kind == COCHANGE_SECTION:
        paths = f.identity.split(PAIR_SEP)
        return [(owner, f.identity) for owner in {module_of(cfg, p) for p in paths}]
    if f.kind not in SIGNALS:
        return []
    owner, _sep, name = f.identity.partition(ID_SEP)
    return [(owner, None if f.kind == CLUSTER_SECTION else name)]


def signals(
    m: Measurement, cfg: Config, ratchet: Sequence[Finding], scoped: set[str]
) -> dict[str, dict[str, list[str]]]:
    """Return module -> section -> the names that fired, for scoring."""
    fired: dict[str, dict[str, list[str]]] = {name: {} for name in scoped}
    reasons = m.extra.get(CLUSTER_RATIO_REASON_KEY)
    for name in ratio_modules(m) & scoped:
        reason = reasons.get(name) if is_map(reasons) else None
        fired[name][CLUSTER_SECTION] = [reason] if isinstance(reason, str) else []
    found = ((f.kind, owner, name) for f in ratchet for owner, name in _owners(f, cfg))
    for kind, owner, name in found:
        if owner in scoped:
            names = fired[owner].setdefault(kind, [])
            names += [] if name is None else [name]
    return fired


def scored(by_section: dict[str, list[str]]) -> tuple[int, str]:
    """Return the module's score and the signals that scored, for the detail."""
    total = 0
    parts: list[str] = []
    for section, (label, points) in SIGNALS.items():
        if section not in by_section:
            continue
        total += points
        names = ", ".join(sorted(by_section[section]))
        if section == CLUSTER_SECTION:
            # The cluster names are the ratio rule's reason, not identities.
            parts.append(
                f"{label} ({points}): {names}" if names else f"{label} ({points})"
            )
        else:
            parts.append(f"{label} {names} ({points})")
    return total, ", ".join(parts)
