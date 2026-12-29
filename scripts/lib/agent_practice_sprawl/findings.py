"""The Finding record every check returns, and the sections a measurement judged."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from agent_practice_sprawl.config.model import Severity
    from agent_practice_sprawl.records import Measurement

SEVERITY_ORDER: Final[dict[Severity, int]] = {"fail": 0, "warn": 1}


@dataclass(frozen=True)
class Finding:
    kind: str
    identity: str
    detail: str
    severity: Severity


def sort_key(f: Finding) -> tuple[int, str, str]:
    return SEVERITY_ORDER[f.severity], f.kind, f.identity


def judged_sections(m: Measurement) -> set[str]:
    """Return the sections whose sources ran and succeeded."""
    ran = {s for owned in m.sections_by_source.values() for s in owned}
    failed = {s for name in m.unavailable for s in m.sections_by_source.get(name, [])}
    return ran - failed
