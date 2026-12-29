"""How a finding reads: its severity, and the words the check that measured it uses."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from agent_practice_sprawl.checks.registry import FAIL_SECTIONS
from agent_practice_sprawl.contracts.check import contract_detail
from agent_practice_sprawl.cycles import cycle_detail
from agent_practice_sprawl.deadcode.scan import dead_code_detail
from agent_practice_sprawl.inspect.leftovers import arch_detail
from agent_practice_sprawl.modshape.cohesion import cohesion_detail
from agent_practice_sprawl.modshape.fan import fan_detail
from agent_practice_sprawl.modshape.folders import folder_sprawl_detail
from agent_practice_sprawl.modshape.shallow import shallow_detail
from agent_practice_sprawl.modshape.weight import weight_detail
from agent_practice_sprawl.reuse import reuse_detail
from agent_practice_sprawl.scope import scope_detail
from agent_practice_sprawl.smells import SECTION_PREFIX, smell_of
from agent_practice_sprawl.writes.check import write_detail
from agent_practice_sprawl.writes.toctou import toctou_detail

if TYPE_CHECKING:
    from agent_practice_sprawl.config import Config, Severity
    from agent_practice_sprawl.records import Measurement


def section_severity(section: str, cfg: Config) -> Severity:
    """Return the configured severity, else the section's default.

    A smell section, ``smell-<id>`` or ``smell-<id>-full``, also takes
    ``[smells.<id>] severity`` and ``[sections.smell-<id>] severity``; every
    smell starts at warn. ``load_catalogue`` has already refused the two
    disagreeing. ``off`` never reaches here: an off smell has no section.
    """
    configured = cfg.section_severity.get(section)
    if configured is not None:
        return configured
    smell_id = smell_of(section)
    if smell_id is not None:
        override = cfg.smells.get(smell_id)
        if override is not None and override.severity in ("fail", "warn"):
            return override.severity
        return cfg.section_severity.get(SECTION_PREFIX + smell_id, "warn")
    return "fail" if section in FAIL_SECTIONS else "warn"


@dataclass(frozen=True)
class RatchetValue:
    """One identity's measured value in a section, and its baseline value if any."""

    section: str
    ident: str
    value: int
    base: int | None


def _fixed_detail(section: str, value: int, was: str, limit: int) -> str | None:
    if section == "functions":
        return f"cyclomatic {value} (baseline {was}, limit {limit})"
    if section == "clones":
        return f"{value} copied lines (baseline {was})"
    smell = f"{value} {'place' if value == 1 else 'places'} (baseline {was})"
    fixed = {"edges": "new import across modules"}
    return fixed.get(section, smell if smell_of(section) is not None else None)


def ratchet_detail(item: RatchetValue, m: Measurement, cfg: Config) -> str:
    section, ident, value = item.section, item.ident, item.value
    was = "none" if item.base is None else str(item.base)
    # Each one words its own sections and gives nothing for the rest.
    worded = (
        _fixed_detail(section, value, was, cfg.cyclomatic_limit),
        arch_detail(section, ident, value, was, m.extra),
        dead_code_detail(section, ident, value, was),
        scope_detail(section, ident, value, was, m.extra),
        cycle_detail(section, ident, value, was, m.extra),
        fan_detail(section, ident, value, was, cfg),
        cohesion_detail(section, ident, value, was, m.extra),
        shallow_detail(section, ident, value, was, m.extra),
        weight_detail(section, ident, value, was, cfg),
        folder_sprawl_detail(section, ident, value, was, cfg),
        toctou_detail(section, ident, value, was),
        write_detail(section, ident, value, was, cfg),
        contract_detail(section, ident),
        reuse_detail(section, ident, value, m.extra, cfg),
    )
    return next(filter(None, worded), f"{value} (baseline {was})")
