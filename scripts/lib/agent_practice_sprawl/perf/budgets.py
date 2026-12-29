"""Run ``[[perf]]`` budgets and ratchet their deterministic counts.

``agent-practice-sprawl perf`` measures each budget (``perf_measure``), judges it against the ``perf``
baseline section and lowers drops. It never runs from ``check`` or the Stop
hook, because budget commands can be slow. Every value is an integer: an
``instructions`` count, a ``count`` key, a ``bytes`` total, or a ``wall`` mean in
microseconds.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import Entry
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.perf.measurement import run_budget
from agent_practice_sprawl.readers.tool_result import ToolResult

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config.perf import PerfBudget

PERF_SECTION: Final = "perf"


@dataclass(frozen=True)
class PerfRun:
    """Integer values by baseline identity, the reason each failed budget gave, and findings."""

    values: dict[str, int]
    unavailable: dict[str, str]
    findings: list[Finding]
    seeded: dict[str, str] = field(default_factory=dict)


def identity(b: PerfBudget, key: str) -> str:
    """Return the baseline identity of ``key``: ``name.key`` for a count, else the name."""
    return f"{b.name}.{key}" if b.kind == "count" else key


def _over(now: float, base: int, tolerance_pct: int) -> bool:
    return now * 100 > base * (100 + tolerance_pct)


def _unit(b: PerfBudget) -> str:
    return " us" if b.kind == "wall" else ""


def _runs(b: PerfBudget) -> str:
    """Return how a ``wall`` budget with its own run count was measured."""
    return "" if b.runs is None else f", {b.runs} runs after {b.warmup} warmup"


def _owned(b: PerfBudget, base: Mapping[str, Entry]) -> set[str]:
    """Return the baseline identities that belong to budget ``b``."""
    prefix = f"{b.name}."
    return {
        i for i in base if i == b.name or (b.kind == "count" and i.startswith(prefix))
    }


def _coverage(
    now: Mapping[str, float], base: Mapping[str, Entry], b: PerfBudget
) -> list[Finding]:
    """Flag baseline identities this run did not produce, and keys new to a seeded budget."""
    owned = _owned(b, base)
    if not owned:
        return []
    produced = {identity(b, key): key for key in now}
    gone = "warn" if b.kind == "wall" else "fail"
    findings = [
        Finding(
            PERF_SECTION,
            ident,
            f"missing from this run (baseline {base[ident].value}{_unit(b)})",
            gone,
        )
        for ident in sorted(owned - produced.keys())
    ]
    findings.extend(
        Finding(
            PERF_SECTION,
            ident,
            f"new key, seeded at {round(now[key])}{_unit(b)}",
            "warn",
        )
        for ident, key in sorted(produced.items())
        if ident not in owned
    )
    return findings


def judge_perf(
    now: Mapping[str, float], base: Mapping[str, Entry], b: PerfBudget
) -> list[Finding]:
    """Return findings for values above baseline plus tolerance, and for keys that came or went.

    A ``wall`` rise or loss warns; the rest fail. A new key on a budget that
    already has entries warns. A budget with no entries at all is left to
    ``ratchet_perf`` to seed.
    """
    severity = "warn" if b.kind == "wall" else "fail"
    unit = _unit(b)
    findings: list[Finding] = []
    for key, value in now.items():
        entry = base.get(identity(b, key))
        if entry is not None and _over(value, entry.value, b.tolerance_pct):
            detail = (
                f"{round(value)}{unit} (baseline {entry.value}{unit}, "
                f"tolerance {b.tolerance_pct}%{_runs(b)})"
            )
            findings.append(Finding(PERF_SECTION, identity(b, key), detail, severity))
    return [*findings, *_coverage(now, base, b)]


def orphan_findings(
    budgets: Sequence[PerfBudget], base: Mapping[str, Entry]
) -> list[Finding]:
    """Warn about baseline entries whose budget is no longer in agent-practice-sprawl.toml."""
    return [
        Finding(
            PERF_SECTION,
            ident,
            "budget no longer in agent-practice-sprawl.toml",
            "warn",
        )
        for ident in sorted(base)
        if not any(_owned(b, {ident: base[ident]}) for b in budgets)
    ]


def ratchet_perf(b: Baseline, values: Mapping[str, int]) -> Baseline:
    """Seed new identities and lower dropped ones. Never raises a value.

    Identities that were not measured are kept as they are.
    """
    section = dict(b.sections.get(PERF_SECTION, {}))
    for ident, value in values.items():
        entry = section.get(ident)
        section[ident] = (
            Entry(value)
            if entry is None
            else replace(entry, value=min(entry.value, value))
        )
    return replace(b, sections={**b.sections, PERF_SECTION: section})


def measure_perf(
    root: Path, budgets: Sequence[PerfBudget], base: Mapping[str, Entry]
) -> PerfRun:
    """Run each budget, judge it against ``base`` and collect integer values by identity."""
    values: dict[str, int] = {}
    unavailable: dict[str, str] = {}
    findings: list[Finding] = []
    seeded: dict[str, str] = {}
    for b in budgets:
        result = run_budget(root, b)
        if isinstance(result, ToolResult):
            unavailable[b.name] = result.error
            continue
        got = {identity(b, key): round(v) for key, v in result.items()}
        values.update(got)
        seeded.update(
            {i: f"{v}{_unit(b)}{_runs(b)}" for i, v in got.items() if i not in base}
        )
        findings.extend(judge_perf(result, base, b))
    return PerfRun(values, unavailable, findings, seeded)
