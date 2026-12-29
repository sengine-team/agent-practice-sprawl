"""Compare a measurement with the baseline."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import Baseline, BaselineError, Entry
from agent_practice_sprawl.checks.details import (
    RatchetValue,
    ratchet_detail,
    section_severity,
)
from agent_practice_sprawl.checks.exceptions import (
    EXCEPTION_SECTION,
    edges as excepted_edges,
)
from agent_practice_sprawl.checks.extras import extra_findings
from agent_practice_sprawl.checks.model import (
    DECLARED_IMPORTS,
    UNPACKAGED_PYTHON,
)
from agent_practice_sprawl.checks.unparsed import UNPARSED_PATHS
from agent_practice_sprawl.config import BOUNDARY_EDGE_SECTIONS, is_residual_pair
from agent_practice_sprawl.findings import Finding, judged_sections, sort_key
from agent_practice_sprawl.jsonshape import strings
from agent_practice_sprawl.lines import large_modules
from agent_practice_sprawl.readers.graph import GRAPH_NOTES
from agent_practice_sprawl.scope import scope_findings

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator, Mapping

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.records import Measurement


BUDGET_WARN_PERCENT: Final = 90
NEW_EXCEPTION: Final = (
    "new [[exception]], not yet accepted; exceptions may only fall: remove it, "
    f"or accept every new one with agent-practice-sprawl accept {EXCEPTION_SECTION} --reason"
)
STALE_EXCEPTION: Final = "stale: this import no longer exists; remove its [[exception]] from agent-practice-sprawl.toml"
DECLARED_EXCEPTION: Final = "both charters declare this public import; remove its [[exception]] from agent-practice-sprawl.toml"


def _budget_findings(m: Measurement, cfg: Config) -> list[Finding]:
    findings: list[Finding] = []
    severity = cfg.section_severity.get("module-budget", "fail")
    for module in cfg.modules:
        lines, budget = m.module_lines.get(module.name, 0), module.budget_lines
        detail = f"{lines} lines of budget {budget}"
        if lines > budget:
            findings.append(Finding("module-budget", module.name, detail, severity))
        elif lines > 0 and lines * 100 >= budget * BUDGET_WARN_PERCENT:
            findings.append(Finding("module-budget", module.name, detail, "warn"))
    return findings


def _large_module_findings(m: Measurement, cfg: Config) -> list[Finding]:
    found = large_modules(cfg, m.module_lines, m.module_source_lines)
    return [
        Finding(
            "large-module",
            name,
            f"{lines} {kind} lines (warn above {cfg.module_warn_lines}); "
            f"split it into smaller {'test ' if kind == 'test' else ''}modules",
            "warn",
        )
        for (name, kind), lines in found.items()
    ]


def _excepted(ratchet: Iterable[Finding], cfg: Config) -> list[Finding]:
    """Drop the ``edges`` findings an exception names; explain a new exception."""
    edges = set(excepted_edges(cfg))
    return [
        replace(f, detail=NEW_EXCEPTION) if f.kind == EXCEPTION_SECTION else f
        for f in ratchet
        if f.kind != "edges" or f.identity not in edges
    ]


def judged_prunable_edges(m: Measurement, held: Mapping[str, Entry]) -> dict[str, int]:
    """Require a measured graph and positive evidence for any coverage gaps."""
    live = m.counts.get("edges")
    if live is None or "edges" not in judged_sections(m):
        raise BaselineError("edge prune requires a successful import graph")
    if any(
        m.extra.get(key) for key in (GRAPH_NOTES, UNPACKAGED_PYTHON, UNPARSED_PATHS)
    ):
        declared = set(strings(m.extra.get(DECLARED_IMPORTS)))
        # A declared identity is exempt by module pair and imported path,
        # regardless of whether every importer was covered.
        if held.keys() - live.keys() - declared:
            raise BaselineError(
                "edge prune requires a complete import graph for undeclared edges"
            )
    return live


def _stale_exceptions(m: Measurement, cfg: Config) -> list[Finding]:
    """Warn on each exception whose import is gone, while ``edges`` is judged."""
    if "edges" not in judged_sections(m):
        return []
    live = m.counts.get("edges", {})
    declared = set(strings(m.extra.get(DECLARED_IMPORTS)))
    return [
        Finding(
            "exception",
            item.edge,
            DECLARED_EXCEPTION if item.edge in declared else STALE_EXCEPTION,
            "warn",
        )
        for item in cfg.exceptions
        if item.edge not in live
    ]


def _judged_values(
    m: Measurement, b: Baseline, section: str, judged: Collection[str]
) -> Iterator[tuple[str, int]]:
    """The values of ``section`` that count; one awaiting its seed keeps residual pairs."""
    awaiting_seed = section not in judged and section not in b.sections
    for ident, value in m.counts.get(section, {}).items():
        if not awaiting_seed or is_residual_pair(section, ident):
            yield ident, value


def _ratchet_findings(m: Measurement, b: Baseline, cfg: Config) -> list[Finding]:
    """Return one finding per identity that is new or above its baseline value."""
    findings: list[Finding] = []
    # A partial boundary scan can prove growth but cannot lower any counts.
    lower_bounds = BOUNDARY_EDGE_SECTIONS & m.counts.keys()
    judged = judged_sections(m)
    for section in judged | lower_bounds:
        known = b.sections.get(section, {})
        severity = section_severity(section, cfg)
        for ident, value in _judged_values(m, b, section, judged):
            entry = known.get(ident)
            base = None if entry is None else entry.value
            if base is None or value > base:
                item = RatchetValue(section, ident, value, base)
                detail = ratchet_detail(item, m, cfg)
                findings.append(Finding(section, ident, detail, severity))
    return findings


def compare(m: Measurement, b: Baseline, cfg: Config) -> list[Finding]:
    """Return every finding, sorted by severity, then kind, then identity.

    ``scope_findings`` runs after the section ratchet and scores the scope
    sections' new findings per module.
    """
    ratchet = _excepted(_ratchet_findings(m, b, cfg), cfg)
    findings = [
        *ratchet,
        *scope_findings(m, cfg, ratchet),
        *_budget_findings(m, cfg),
        *extra_findings(m),
        *_stale_exceptions(m, cfg),
    ]
    findings += [
        Finding(
            "large-file", path, f"{lines} lines (warn above {cfg.warn_lines})", "warn"
        )
        for path, lines in m.large_files.items()
    ]
    findings += [
        Finding(
            "large-file",
            path,
            f"{lines} lines (test file, warn above {cfg.test_warn_lines})",
            "warn",
        )
        for path, lines in m.large_test_files.items()
    ]
    findings += _large_module_findings(m, cfg)
    for row in m.wide_folders:
        kind = row["kind"]
        qualifier = "test folder, " if kind == "test" else ""
        detail = f"{row['files']} {kind} files ({qualifier}warn above {row['limit']})"
        findings.append(Finding("wide-folder", row["folder"], detail, "warn"))
    findings += [
        Finding("tool-unavailable", name, reason, "warn")
        for name, reason in m.unavailable.items()
    ]
    return sorted(findings, key=sort_key)
