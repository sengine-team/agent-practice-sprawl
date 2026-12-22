"""Guards on how a module's budget may grow: the line ceiling and repeated raises."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from agent_practice_sprawl.budget_guard.ceiling import ceiling_findings
from agent_practice_sprawl.budget_guard.redesign import redesign_findings

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.findings import Finding
    from agent_practice_sprawl.records import Measurement


def budget_guard_findings(
    root: Path,
    cfg: Config,
    m: Measurement,
    since: str,
    grants: Mapping[str, str] | None = None,
) -> list[Finding]:
    """The ceiling findings, then the redesign findings (``since`` is the branch base)."""
    return [
        *ceiling_findings(root, cfg, m.module_source_lines, date.today()),
        *redesign_findings(root, cfg, since, date.today(), grants),
    ]
