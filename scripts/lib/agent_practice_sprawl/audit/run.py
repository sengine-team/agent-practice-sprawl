"""Run every part of the audit."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.audit.hotspots import collect_edges, integration_hotspots
from agent_practice_sprawl.audit.limits import check_config_looseness, check_functions
from agent_practice_sprawl.audit.model import (
    AuditReport,
    ConfigLooseness,
    FunctionFinding,
    IntegrationHotspot,
    ModuleFinding,
)
from agent_practice_sprawl.files import listed_files, matches
from agent_practice_sprawl.modshape.standards import (
    DEFAULT_MAX_MODULE_DECISIONS,
    language_for_path,
)
from agent_practice_sprawl.modshape.weight import source_decisions
from agent_practice_sprawl.readers.functions import FunctionMetric, run_lizard
from agent_practice_sprawl.readers.tool_result import ToolResult

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.graph import FileEdge


def _partition_files(
    root: Path, cfg: Config
) -> tuple[list[str], list[str], tuple[str, ...]]:
    """Return ``(source_files, test_files, active_languages)``."""
    all_files = listed_files(root)
    excluded = (*cfg.generated, *cfg.vendor)
    test_files = [
        p for p in all_files if matches(p, cfg.tests) and not matches(p, excluded)
    ]
    test_set = set(test_files)
    source_files = [
        p
        for p in all_files
        if matches(p, cfg.source) and p not in test_set and not matches(p, excluded)
    ]
    langs = sorted(
        {lang for p in source_files if (lang := language_for_path(p)) is not None}
    )
    return source_files, test_files, tuple(langs)


def _build_recommendations(
    looseness: Sequence[ConfigLooseness],
    func_findings: Sequence[FunctionFinding],
    mod_findings: Sequence[ModuleFinding],
    hotspots: Sequence[IntegrationHotspot],
) -> tuple[str, ...]:
    recs: list[str] = []
    if looseness:
        names = ", ".join(item.setting for item in looseness[:3])
        recs.append(f"Tighten loose config limits toward base standards: {names}.")
    if hotspots:
        top_mod = hotspots[0]
        recs.append(
            f"Split or decouple top integration hotspot '{top_mod.module}' "
            f"(score {top_mod.integration_score}, fan-in {top_mod.fan_in}, "
            f"fan-out {top_mod.fan_out}, decisions {top_mod.decisions})."
        )
    if func_findings:
        top_fn = func_findings[0]
        recs.append(
            f"Simplify '{top_fn.path}::{top_fn.name}' ({', '.join(top_fn.reasons)})."
        )
    if mod_findings:
        top_heavy = mod_findings[0]
        recs.append(
            f"Split heavy module '{top_heavy.module}' "
            f"({top_heavy.decisions} decisions > {top_heavy.max_decisions})."
        )
    if not recs:
        recs.append("No base-standard violations found.")
    return tuple(recs)


def run_audit(
    root: Path,
    cfg: Config,
    *,
    top: int = 10,
    funcs: Sequence[FunctionMetric] | None = None,
    edges: Sequence[FileEdge] | None = None,
) -> AuditReport:
    """Evaluate ``root`` against per-language base standards without mutating state."""
    source_files, test_files, languages = _partition_files(root, cfg)
    notes: list[str] = []

    if funcs is None:
        lizard_result = run_lizard(root, source_files)
        if isinstance(lizard_result, ToolResult):
            notes.append(f"lizard unavailable: {lizard_result.error}")
            measured_funcs: Sequence[FunctionMetric] = ()
        else:
            measured_funcs = lizard_result
    else:
        measured_funcs = funcs

    if edges is None:
        measured_edges: Sequence[FileEdge] = collect_edges(
            root, cfg, source_files, notes
        )
    else:
        measured_edges = edges

    looseness = check_config_looseness(cfg, languages)
    func_findings = check_functions(measured_funcs)
    decisions = source_decisions(root, cfg, measured_funcs, source_files)
    mod_findings = tuple(
        ModuleFinding(
            module=mod,
            decisions=total,
            max_decisions=DEFAULT_MAX_MODULE_DECISIONS,
        )
        for mod, total in sorted(
            decisions.items(), key=lambda pair: (-pair[1], pair[0])
        )
        if total > DEFAULT_MAX_MODULE_DECISIONS
    )
    hotspots = integration_hotspots(cfg, measured_edges, test_files, decisions, top)
    recommendations = _build_recommendations(
        looseness, func_findings, mod_findings, hotspots
    )
    return AuditReport(
        languages=languages,
        config_looseness=looseness,
        function_findings=func_findings,
        module_findings=mod_findings,
        integration_hotspots=hotspots,
        recommendations=recommendations,
        notes=tuple(notes),
    )
