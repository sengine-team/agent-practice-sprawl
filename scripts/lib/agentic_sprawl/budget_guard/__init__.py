"""Guards on how a module's budget may grow: the line ceiling and repeated raises."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from agentic_sprawl.budget_guard.ceiling import ceiling_findings
from agentic_sprawl.budget_guard.redesign import redesign_findings

if TYPE_CHECKING:
    from pathlib import Path

    from agentic_sprawl.config import Config
    from agentic_sprawl.findings import Finding
    from agentic_sprawl.records import Measurement


def budget_guard_findings(
    root: Path, cfg: Config, m: Measurement, since: str
) -> list[Finding]:
    """The ceiling findings, then the redesign findings (``since`` is the branch base)."""
    return [
        *ceiling_findings(root, cfg, m.module_source_lines, date.today()),
        *redesign_findings(root, cfg, since, date.today()),
    ]
