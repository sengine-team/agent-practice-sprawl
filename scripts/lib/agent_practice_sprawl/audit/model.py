"""What an audit reports."""

from __future__ import annotations

from dataclasses import dataclass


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
