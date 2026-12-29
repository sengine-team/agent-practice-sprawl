"""Score each module's scope signals and add ``refactor-due`` and ``no-charter``.

Points come from this run's new findings in the scope sections. Each signal
kind scores at most once per module (Ruling V amended): a capability 2, the
cluster signal 2, a consumer 1, public surface 1, prefix groups 1 and
co-change 1, however many identities of that kind are new. The cluster
signal also scores while the ratio rule holds, from
``extra["scope-cluster-ratio"]``. A co-change pair scores for each module it
touches.

``first_check_detail`` lists a new module's signals for its seeding warning.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.findings import Finding, judged_sections
from agent_practice_sprawl.jsonshape import is_map
from agent_practice_sprawl.scope.measurement import (
    CAPABILITY_SECTION,
    CLUSTER_RATIO_REASON_KEY,
    CLUSTER_SECTION,
    CLUSTERS_NAME,
    CONSUMER_SECTION,
    PREFIX_SECTION,
    SCOPE_SECTIONS,
    module_id,
)
from agent_practice_sprawl.scope.scoring import SIGNALS, ratio_modules, scored, signals

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.config import Config, Severity
    from agent_practice_sprawl.records import Measurement

REFACTOR_SCORE: Final = 3
REFACTOR_ADVICE: Final = (
    "Stop adding to this module. Use refactor-into-modules, "
    "or have the accountable overseer widen the charter in agent-practice-sprawl.toml."
)
NO_CHARTER_DETAIL: Final = (
    "owns is empty; record the module's one job in agent-practice-sprawl.toml"
)


FIRST_CHECK_SECTIONS: Final = (CAPABILITY_SECTION, CONSUMER_SECTION, PREFIX_SECTION)
"""Sections whose entries are signals on a new module's first check.

Each is judged against the charter or the files as they are, not against an
earlier value. Public surface only fires on growth and co-change reads
history from before the module existed, so neither applies to a new module.
"""


def _first_clusters(m: Measurement, name: str) -> list[str] | None:
    """The cluster signal of a new module: the ratio rule, or 2+ big clusters."""
    if name in ratio_modules(m):
        reasons = m.extra.get(CLUSTER_RATIO_REASON_KEY)
        reason = reasons.get(name) if is_map(reasons) else None
        return [reason] if isinstance(reason, str) else []
    big = m.counts.get(CLUSTER_SECTION, {}).get(module_id(name, CLUSTERS_NAME), 0)
    return [f"{big} clusters of 3+ files"] if big > 1 else None


def first_check_detail(m: Measurement, name: str) -> str | None:
    """Return the scope signals a new module shows on its first check, or None.

    Its entries are seeded, so the ratchet sees nothing new; this lists what
    it would have scored: the cluster signal (with no earlier count, 2 or more
    clusters of 3+ files are a new one), capabilities and consumers outside
    the charter, and prefix groups. Only judged sections count.
    """
    judged = judged_sections(m)
    fired: dict[str, list[str]] = {}
    clustered = _first_clusters(m, name) if CLUSTER_SECTION in judged else None
    if clustered is not None:
        fired[CLUSTER_SECTION] = clustered
    prefix = module_id(name, "")
    for section in FIRST_CHECK_SECTIONS:
        names = [
            ident.removeprefix(prefix)
            for ident in m.counts.get(section, {})
            if ident.startswith(prefix)
        ]
        if names and section in judged:
            fired[section] = names
    if not fired:
        return None
    total, listed = scored(fired)
    stated = f"{listed}; score {total}; refactor-due starts at {REFACTOR_SCORE}."
    return f"{stated} {REFACTOR_ADVICE}" if total >= REFACTOR_SCORE else stated


def scope_findings(
    m: Measurement, cfg: Config, ratchet: Sequence[Finding]
) -> list[Finding]:
    """Return ``refactor-due`` for modules scoring 3 or more, and ``no-charter``.

    ``ratchet`` holds the section findings ``compare`` already computed for
    this run. Both kinds appear only when the scope sections ran.
    ``refactor-due`` fails in enforce mode and warns in observe mode.
    ``no-charter`` warns for each module with an empty ``owns``, except the
    built-in ``tests`` and ``unassigned`` modules.
    """
    ran = {s for owned in m.sections_by_source.values() for s in owned}
    if not ran & set(SCOPE_SECTIONS):
        return []
    modules = [mod for mod in cfg.modules if mod.name not in CHARTERLESS_MODULES]
    findings = [
        Finding("no-charter", mod.name, NO_CHARTER_DETAIL, "warn")
        for mod in modules
        if not (mod.owns or "").strip()
    ]
    if not judged_sections(m) & set(SIGNALS):
        return findings
    severity: Severity = "fail" if cfg.mode == "enforce" else "warn"
    fired = signals(m, cfg, ratchet, {mod.name for mod in modules})
    for name in sorted(fired):
        total, listed = scored(fired[name])
        if total >= REFACTOR_SCORE:
            detail = f"score {total}: {listed}. {REFACTOR_ADVICE}"
            findings.append(Finding("refactor-due", name, detail, severity))
    return findings
