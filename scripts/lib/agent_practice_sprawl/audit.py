"""Read-only audit against per-language base standards and integration hotspots."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.files import listed_files, matches
from agent_practice_sprawl.lines import is_test_module, module_of
from agent_practice_sprawl.modshape.fan import module_links
from agent_practice_sprawl.modshape.standards import (
    DEFAULT_MAX_FILES_PER_DIR,
    DEFAULT_MAX_MODULE_DECISIONS,
    DEFAULT_MAX_MODULE_LINES,
    LANGUAGE_STANDARDS,
    language_for_path,
)
from agent_practice_sprawl.modshape.weight import source_decisions
from agent_practice_sprawl.readers.functions import FunctionMetric, run_lizard
from agent_practice_sprawl.readers.graph import (
    FileEdge,
    graph_python_files,
    python_file_edges,
    python_packages,
    ts_file_edges,
)
from agent_practice_sprawl.readers.tools import ToolResult

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config

HOTSPOT_MIN_DEGREE: Final = 3
HOTSPOT_MIN_DECISIONS: Final = 50


@dataclass(frozen=True)
class ConfigLooseness:
    """One configured limit that is looser than or unset relative to base standards."""

    setting: str
    configured: str
    standard: str
    detail: str


@dataclass(frozen=True)
class FunctionFinding:
    """One function exceeding its language's base complexity, length or parameter limit."""

    path: str
    name: str
    line: int
    language: str
    ccn: int
    max_ccn: int
    nloc: int
    max_nloc: int
    params: int
    max_params: int
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class ModuleFinding:
    """One source module exceeding the base decision limit."""

    module: str
    decisions: int
    max_decisions: int


@dataclass(frozen=True)
class IntegrationHotspot:
    """One module ranked by integration-point complexity."""

    module: str
    fan_in: int
    fan_out: int
    boundary_edges: int
    decisions: int
    integration_score: int
    hub_pressure: int


@dataclass(frozen=True)
class AuditReport:
    """Full read-only audit result against per-language base standards."""

    languages: tuple[str, ...]
    config_looseness: tuple[ConfigLooseness, ...]
    function_findings: tuple[FunctionFinding, ...]
    module_findings: tuple[ModuleFinding, ...]
    integration_hotspots: tuple[IntegrationHotspot, ...]
    recommendations: tuple[str, ...]
    notes: tuple[str, ...] = ()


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


def _strictest_ccn_limit(languages: Sequence[str]) -> int:
    limits = [
        LANGUAGE_STANDARDS[lang].max_func_ccn
        for lang in languages
        if lang in LANGUAGE_STANDARDS and LANGUAGE_STANDARDS[lang].max_func_ccn > 0
    ]
    return min(limits) if limits else 15


def _check_config_looseness(
    cfg: Config, languages: Sequence[str]
) -> tuple[ConfigLooseness, ...]:
    findings: list[ConfigLooseness] = []
    if cfg.module_decision_limit is None:
        findings.append(
            ConfigLooseness(
                setting="growth.module_decision_limit",
                configured="unset",
                standard=str(DEFAULT_MAX_MODULE_DECISIONS),
                detail=f"unset (base standard: {DEFAULT_MAX_MODULE_DECISIONS})",
            )
        )
    elif cfg.module_decision_limit > DEFAULT_MAX_MODULE_DECISIONS:
        findings.append(
            ConfigLooseness(
                setting="growth.module_decision_limit",
                configured=str(cfg.module_decision_limit),
                standard=str(DEFAULT_MAX_MODULE_DECISIONS),
                detail=(
                    f"{cfg.module_decision_limit} > base standard "
                    f"{DEFAULT_MAX_MODULE_DECISIONS}"
                ),
            )
        )
    if cfg.folder_warn_files > DEFAULT_MAX_FILES_PER_DIR:
        findings.append(
            ConfigLooseness(
                setting="growth.folder_warn_files",
                configured=str(cfg.folder_warn_files),
                standard=str(DEFAULT_MAX_FILES_PER_DIR),
                detail=(
                    f"{cfg.folder_warn_files} > base standard "
                    f"{DEFAULT_MAX_FILES_PER_DIR}"
                ),
            )
        )
    base_ccn = _strictest_ccn_limit(languages)
    if cfg.cyclomatic_limit > base_ccn:
        findings.append(
            ConfigLooseness(
                setting="growth.cyclomatic_limit",
                configured=str(cfg.cyclomatic_limit),
                standard=str(base_ccn),
                detail=f"{cfg.cyclomatic_limit} > base standard {base_ccn}",
            )
        )
    if cfg.module_warn_lines > DEFAULT_MAX_MODULE_LINES:
        findings.append(
            ConfigLooseness(
                setting="growth.module_warn_lines",
                configured=str(cfg.module_warn_lines),
                standard=str(DEFAULT_MAX_MODULE_LINES),
                detail=(
                    f"{cfg.module_warn_lines} > base standard "
                    f"{DEFAULT_MAX_MODULE_LINES}"
                ),
            )
        )
    if cfg.hard_limits.hard_max_module_lines > DEFAULT_MAX_MODULE_LINES:
        findings.append(
            ConfigLooseness(
                setting="hard_limits.hard_max_module_lines",
                configured=str(cfg.hard_limits.hard_max_module_lines),
                standard=str(DEFAULT_MAX_MODULE_LINES),
                detail=(
                    f"{cfg.hard_limits.hard_max_module_lines} > base standard "
                    f"{DEFAULT_MAX_MODULE_LINES}"
                ),
            )
        )
    return tuple(findings)


def _check_functions(
    funcs: Sequence[FunctionMetric],
) -> tuple[FunctionFinding, ...]:
    findings: list[FunctionFinding] = []
    for fn in funcs:
        lang = language_for_path(fn.path)
        if lang is None:
            continue
        std = LANGUAGE_STANDARDS.get(lang)
        if std is None or std.max_func_ccn == 0:
            continue
        reasons: list[str] = []
        if fn.ccn > std.max_func_ccn:
            reasons.append(f"ccn {fn.ccn} > {std.max_func_ccn}")
        if fn.nloc > std.max_func_nloc:
            reasons.append(f"nloc {fn.nloc} > {std.max_func_nloc}")
        if fn.params > std.max_func_params:
            reasons.append(f"params {fn.params} > {std.max_func_params}")
        if reasons:
            findings.append(
                FunctionFinding(
                    path=fn.path,
                    name=fn.name,
                    line=fn.line,
                    language=lang,
                    ccn=fn.ccn,
                    max_ccn=std.max_func_ccn,
                    nloc=fn.nloc,
                    max_nloc=std.max_func_nloc,
                    params=fn.params,
                    max_params=std.max_func_params,
                    reasons=tuple(reasons),
                )
            )
    findings.sort(key=lambda item: (-item.ccn, -item.nloc, item.path, item.line))
    return tuple(findings)


def _collect_edges(
    root: Path, cfg: Config, source_files: Sequence[str], notes: list[str]
) -> list[FileEdge]:
    edges: list[FileEdge] = []
    py_files = graph_python_files(source_files, cfg)
    if py_files:
        found = python_packages(root, py_files, cfg.python_roots)
        py_result = python_file_edges(root, cfg, found=found)
        if isinstance(py_result, ToolResult):
            notes.append(f"python import graph unavailable: {py_result.error}")
        else:
            edges.extend(py_result)
    ts_result = ts_file_edges(root, cfg)
    if isinstance(ts_result, ToolResult):
        notes.append(f"typescript import graph unavailable: {ts_result.error}")
    else:
        edges.extend(ts_result)
    return edges


def _boundary_edge_counts(
    cfg: Config, edges: Sequence[FileEdge], test_set: set[str]
) -> Counter[str]:
    counts: Counter[str] = Counter()
    for edge in edges:
        if edge.importer in test_set or edge.imported in test_set:
            continue
        source = module_of(cfg, edge.importer)
        target = module_of(cfg, edge.imported)
        if source == target or is_test_module(source) or is_test_module(target):
            continue
        counts[source] += 1
        counts[target] += 1
    return counts


def _integration_hotspots(
    cfg: Config,
    edges: Sequence[FileEdge],
    test_files: Sequence[str],
    decisions: Counter[str],
    top: int,
) -> tuple[IntegrationHotspot, ...]:
    test_set = set(test_files)
    importers, imported = module_links(cfg, edges, test_set)
    boundary_counts = _boundary_edge_counts(cfg, edges, test_set)
    candidate_modules = (
        {m.name for m in cfg.modules} | set(importers) | set(imported) | set(decisions)
    )
    all_hotspots: list[IntegrationHotspot] = []
    for mod in candidate_modules:
        if mod in CHARTERLESS_MODULES or is_test_module(mod):
            continue
        fan_in = len(importers.get(mod, ()))
        fan_out = len(imported.get(mod, ()))
        dec = decisions.get(mod, 0)
        score = (fan_in + fan_out) * dec
        if score <= 0:
            continue
        all_hotspots.append(
            IntegrationHotspot(
                module=mod,
                fan_in=fan_in,
                fan_out=fan_out,
                boundary_edges=boundary_counts.get(mod, 0),
                decisions=dec,
                integration_score=score,
                hub_pressure=fan_in * fan_out,
            )
        )
    strict = [
        h
        for h in all_hotspots
        if (h.fan_in + h.fan_out) >= HOTSPOT_MIN_DEGREE
        and h.decisions >= HOTSPOT_MIN_DECISIONS
    ]
    selected = strict if strict else all_hotspots
    selected.sort(
        key=lambda item: (-item.integration_score, -item.hub_pressure, item.module)
    )
    return tuple(selected[: max(0, top)])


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
        measured_edges: Sequence[FileEdge] = _collect_edges(
            root, cfg, source_files, notes
        )
    else:
        measured_edges = edges

    looseness = _check_config_looseness(cfg, languages)
    func_findings = _check_functions(measured_funcs)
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
    hotspots = _integration_hotspots(cfg, measured_edges, test_files, decisions, top)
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


def audit_to_dict(report: AuditReport) -> dict[str, object]:
    """Serialize ``report`` to a JSON-compatible dictionary."""
    return {
        "languages": list(report.languages),
        "config_looseness": [
            {
                "setting": item.setting,
                "configured": item.configured,
                "standard": item.standard,
                "detail": item.detail,
            }
            for item in report.config_looseness
        ],
        "function_findings": [
            {
                "path": item.path,
                "name": item.name,
                "line": item.line,
                "language": item.language,
                "ccn": item.ccn,
                "max_ccn": item.max_ccn,
                "nloc": item.nloc,
                "max_nloc": item.max_nloc,
                "params": item.params,
                "max_params": item.max_params,
                "reasons": list(item.reasons),
            }
            for item in report.function_findings
        ],
        "module_findings": [
            {
                "module": item.module,
                "decisions": item.decisions,
                "max_decisions": item.max_decisions,
            }
            for item in report.module_findings
        ],
        "integration_hotspots": [
            {
                "module": item.module,
                "fan_in": item.fan_in,
                "fan_out": item.fan_out,
                "boundary_edges": item.boundary_edges,
                "decisions": item.decisions,
                "integration_score": item.integration_score,
                "hub_pressure": item.hub_pressure,
            }
            for item in report.integration_hotspots
        ],
        "recommendations": list(report.recommendations),
        "notes": list(report.notes),
    }


def format_audit_text(report: AuditReport, *, top: int = 10) -> str:
    """Render ``report`` as human-readable text."""
    lines: list[str] = ["Base-standards audit (read-only)"]
    langs = ", ".join(report.languages) if report.languages else "none"
    lines.append(f"Languages: {langs}")
    lines.append("")

    lines.append(f"Config looseness ({len(report.config_looseness)}):")
    if report.config_looseness:
        lines.extend(
            f"  - {item.setting}: {item.detail}" for item in report.config_looseness
        )
    else:
        lines.append("  (none)")
    lines.append("")

    shown_funcs = report.function_findings[: max(0, top)]
    lines.append(
        f"Function complexity findings ({len(report.function_findings)}, showing {len(shown_funcs)}):"
    )
    if shown_funcs:
        lines.extend(
            f"  - {item.path}:{item.line} {item.name} [{item.language}] ({', '.join(item.reasons)})"
            for item in shown_funcs
        )
    else:
        lines.append("  (none)")
    lines.append("")

    lines.append(f"Module decision findings ({len(report.module_findings)}):")
    if report.module_findings:
        lines.extend(
            f"  - {item.module}: {item.decisions} decisions (limit {item.max_decisions})"
            for item in report.module_findings
        )
    else:
        lines.append("  (none)")
    lines.append("")

    lines.append(f"Integration-point hotspots ({len(report.integration_hotspots)}):")
    if report.integration_hotspots:
        lines.extend(
            f"  - {item.module}: score={item.integration_score} "
            f"(fan_in={item.fan_in}, fan_out={item.fan_out}, "
            f"boundary_edges={item.boundary_edges}, decisions={item.decisions}, "
            f"hub_pressure={item.hub_pressure})"
            for item in report.integration_hotspots
        )
    else:
        lines.append("  (none)")
    lines.append("")

    lines.append("Recommendations:")
    lines.extend(f"  - {rec}" for rec in report.recommendations)
    if report.notes:
        lines.append("")
        lines.append("Notes:")
        lines.extend(f"  - {note}" for note in report.notes)
    return "\n".join(lines) + "\n"
