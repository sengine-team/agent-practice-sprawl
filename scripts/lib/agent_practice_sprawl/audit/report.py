"""Print an audit as text or JSON."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.audit.model import AuditReport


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


def _listing(title: str, rows: Sequence[str]) -> list[str]:
    """A titled list with a blank line after it, or ``(none)``."""
    return [f"{title}:", *([f"  - {row}" for row in rows] or ["  (none)"]), ""]


def format_audit_text(report: AuditReport, *, top: int = 10) -> str:
    """Render ``report`` as human-readable text."""
    loose = report.config_looseness
    funcs = report.function_findings
    shown = funcs[: max(0, top)]
    modules = report.module_findings
    hotspots = report.integration_hotspots
    lines = [
        "Base-standards audit (read-only)",
        f"Languages: {', '.join(report.languages) or 'none'}",
        "",
        *_listing(
            f"Config looseness ({len(loose)})",
            [f"{item.setting}: {item.detail}" for item in loose],
        ),
        *_listing(
            f"Function complexity findings ({len(funcs)}, showing {len(shown)})",
            [
                f"{item.path}:{item.line} {item.name} [{item.language}] ({', '.join(item.reasons)})"
                for item in shown
            ],
        ),
        *_listing(
            f"Module decision findings ({len(modules)})",
            [
                f"{item.module}: {item.decisions} decisions (limit {item.max_decisions})"
                for item in modules
            ],
        ),
        *_listing(
            f"Integration-point hotspots ({len(hotspots)})",
            [
                f"{item.module}: score={item.integration_score} "
                f"(fan_in={item.fan_in}, fan_out={item.fan_out}, "
                f"boundary_edges={item.boundary_edges}, decisions={item.decisions}, "
                f"hub_pressure={item.hub_pressure})"
                for item in hotspots
            ],
        ),
        "Recommendations:",
        *(f"  - {rec}" for rec in report.recommendations),
    ]
    if report.notes:
        lines += ["", "Notes:", *(f"  - {note}" for note in report.notes)]
    return "\n".join(lines) + "\n"
