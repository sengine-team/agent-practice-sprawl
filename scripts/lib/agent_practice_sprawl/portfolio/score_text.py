"""Print the scorecard, with the change since last week."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_list, is_object

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.portfolio.module_figures import Json


def _week(text: object) -> tuple[int, int] | None:
    try:
        year, week, _ = date.fromisoformat(str(text)).isocalendar()
    except ValueError:
        return None
    return year, week


def _debt_delta(row: Json, older: Sequence[Json]) -> int | None:
    """The change since the first of ``older`` that has the row's repo."""
    found = (_row_for(snap, row.get("repo")) for snap in older)
    old = next((item for item in found if item is not None), None)
    if old is None:
        return None
    now, before = row.get("seeded_debt"), old.get("seeded_debt")
    return now - before if isinstance(now, int) and isinstance(before, int) else None


def add_weekly_deltas(snapshot: Json, day: date, earlier: Sequence[Json]) -> None:
    """Set ``seeded_debt_delta`` from the newest snapshot of an earlier ISO week.

    ``earlier`` is newest first; ``None`` when no earlier week has the repo's row.
    """
    this_week = day.isocalendar()[:2]
    weeks = [(_week(snap.get("date")), snap) for snap in earlier]
    older = [snap for week, snap in weeks if week is not None and week < this_week]
    rows = snapshot.get("scorecard")
    for row in rows if is_list(rows) else []:
        if is_object(row):
            row["seeded_debt_delta"] = _debt_delta(row, older)


def _row_for(snap: Json, repo: object) -> Json | None:
    rows = snap.get("scorecard")
    for item in rows if is_list(rows) else []:
        if is_object(item) and item.get("repo") == repo:
            return item
    return None


def _cell(value: object) -> str:
    if value is None:
        return "-"
    if is_list(value):
        return ", ".join(str(v) for v in value) or "none"
    if is_object(value):
        return ", ".join(f"{k} {v}" for k, v in value.items()) or "none"
    return str(value)


COLUMNS: Final = (
    ("repo", "Repo"),
    ("mode", "Mode"),
    ("graph_outside_files", "Outside graph"),
    ("unavailable_sources", "Sources not run"),
    ("seeded_debt", "Seeded debt"),
    ("seeded_debt_delta", "Weekly change"),
    ("largest_module_lines", "Largest module"),
    ("median_module_lines", "Median module"),
    ("largest_test_module_lines", "Largest test module"),
    ("max_fan_in", "Max fan-in"),
    ("max_fan_out", "Max fan-out"),
    ("graph_coverage_pct", "Graph coverage %"),
    ("claimed_test_lines_pct", "Claimed test lines %"),
    ("selected_runs_pct", "Selective runs %"),
    ("gate_baseline_ms", "CI baseline ms"),
    ("gate_mean_ms", "CI mean ms"),
    ("gate_variance_ms2", "CI variance ms²"),
    ("gate_samples", "CI samples"),
    ("architecture_counts", "Architecture entries"),
    ("error", "Error"),
)


def scorecard_lines(snapshot: Json) -> list[str]:
    """The scorecard as a Markdown table; empty when no repo has a charter."""
    rows = snapshot.get("scorecard")
    items = [r for r in rows if is_object(r)] if is_list(rows) else []
    if not items:
        return []
    head = "| " + " | ".join(title for _, title in COLUMNS) + " |"
    rule = "|" + " --- |" * len(COLUMNS)
    body = [
        "| " + " | ".join(_cell(r.get(key)) for key, _ in COLUMNS) + " |" for r in items
    ]
    return [head, rule, *body, *_debt_not_falling(items)]


def _debt_not_falling(rows: Sequence[Json]) -> list[str]:
    """Name each repo whose seeded debt did not fall, or whose change is unknown."""
    held = [
        f"{row.get('repo')} ({delta:+d})"
        for row in rows
        if isinstance(delta := row.get("seeded_debt_delta"), int)
        and delta >= 0
        and row.get("seeded_debt")
    ]
    unknown = [
        str(row.get("repo"))
        for row in rows
        if row.get("seeded_debt_delta") is None and row.get("seeded_debt") != 0
    ]
    lines: list[str] = []
    if held:
        text = "Seeded debt must fall each week. It did not in"
        lines += ["", f"{text}: {', '.join(held)}."]
    if unknown:
        text = "The weekly change in seeded debt is unknown for"
        lines += ["", f"{text}: {', '.join(unknown)}."]
    return lines
