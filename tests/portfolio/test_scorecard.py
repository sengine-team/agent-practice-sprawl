"""Tests for the weekly portfolio scorecard rows."""

from __future__ import annotations

import json
from datetime import date
from typing import TYPE_CHECKING

from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.portfolio.scorecard import (
    add_weekly_deltas,
    scorecard_lines,
    scorecard_row,
)
from agent_practice_sprawl.tools import ToolResult, failed
from test_command import commit_repo

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

CONFIG = """[growth]
mode = "enforce"
source = ["**"]
tests = ["tests/**"]
[[module]]
name = "core"
paths = ["core/**"]
budget_lines = 100
owns = "Holds the core code for the scorecard test repo."
reason = "the core module is kept apart from the app code"
exceptions = [{ import = "app", reason = "kept until the app split lands", expires = 2027-01-31 }]
[[perf]]
name = "gate"
kind = "wall"
command = ["true"]
tolerance_pct = 20
reason = "the gate must stay fast for every change"
"""
BASELINE = {
    "version": 1,
    "sections": {
        "edges": {"a -> b": {"value": 1}, "b -> c": {"value": 1}},
        "perf": {"gate:wall_ms": {"value": 900}},
    },
}
MEASURED = {
    "module_lines": {"core": 40, "app": 10, "agent-practice-sprawl": 25},
    "counts": {"module-fan-in": {"core": 3}, "module-fan-out": {"app": 2}},
    "extra": {"graph_unpackaged_python": 4},
    "unavailable": {"module-cycles": "timed out", "scope": "timed out"},
}

SIZE_KEYS = ("largest_module_lines", "median_module_lines", "max_fan_in", "max_fan_out")


def _repo(tmp_path: Path, baseline: str | None) -> Path:
    files = {"agent-practice-sprawl.toml": CONFIG, "core/a.py": "x = 1\n"}
    if baseline is not None:
        files[".agent-practice-sprawl/baseline.json"] = baseline
    commit_repo(tmp_path / "repo", files)
    return tmp_path / "repo"


def _measured(data: object) -> ToolResult:
    return ToolResult(ok=True, stdout=json.dumps(data), error="")


def test_row_reads_measure_baseline_exceptions_perf_and_mode(tmp_path: Path) -> None:
    path = _repo(tmp_path, json.dumps(BASELINE))
    row = scorecard_row(
        "repo", path, parse_config(CONFIG), lambda _: _measured(MEASURED)
    )
    keys = "mode perf_budgets baseline_items dated_exceptions seeded_debt graph_outside_files"
    shown = [row[k] for k in (*keys.split(), *SIZE_KEYS)]
    assert shown == ["enforce", 1, 2, 1, 3, 4, 40, 25, 3, 2]
    assert row["perf_values"] == {"gate:wall_ms": 900}
    assert row["unavailable_sources"] == ["module-cycles", "scope"]


def test_row_without_baseline_perf_or_fan_data(tmp_path: Path) -> None:
    cfg = parse_config('[growth]\nsource = ["**"]\n')
    row = scorecard_row(
        "repo", _repo(tmp_path, None), cfg, lambda _: _measured({"module_lines": {}})
    )
    assert (row["mode"], row["perf_budgets"], row["perf_values"]) == ("observe", 0, {})
    assert (row["seeded_debt"], row["max_fan_in"], row["max_fan_out"]) == (
        0,
        None,
        None,
    )
    assert row["largest_module_lines"] == row["median_module_lines"] == 0


def test_failed_measure_or_bad_baseline_is_an_error(tmp_path: Path) -> None:
    cfg = parse_config(CONFIG)
    path = _repo(tmp_path, json.dumps(BASELINE))
    gone = scorecard_row("repo", path, cfg, lambda _: failed("measure: timed out"))
    assert gone["error"] == "measure: timed out"
    assert gone["seeded_debt"] == 3
    text = ToolResult(ok=True, stdout="not json", error="")
    assert "not JSON" in str(scorecard_row("repo", path, cfg, lambda _: text)["error"])
    bad = scorecard_row("r", _repo(tmp_path / "b", "{}"), cfg, lambda _: _measured({}))
    assert "baseline" in str(bad["error"])
    assert "seeded_debt" not in bad


def test_weekly_delta_uses_newest_earlier_week() -> None:
    snapshot: dict[str, object] = {
        "scorecard": [
            {"repo": "a", "seeded_debt": 7},
            {"repo": "new", "seeded_debt": 1},
        ]
    }
    earlier: list[dict[str, object]] = [
        {"date": "2026-12-21", "scorecard": [{"repo": "a", "seeded_debt": 100}]},
        {"date": "2026-12-15", "scorecard": [{"repo": "a", "seeded_debt": 9}]},
        {"date": "2026-12-08", "scorecard": [{"repo": "a", "seeded_debt": 50}]},
    ]
    add_weekly_deltas(snapshot, date(2026, 12, 22), earlier)
    assert snapshot["scorecard"] == [
        {"repo": "a", "seeded_debt": 7, "seeded_debt_delta": -2},
        {"repo": "new", "seeded_debt": 1, "seeded_debt_delta": None},
    ]


def test_lines_render_a_table_or_nothing() -> None:
    assert scorecard_lines({}) == []
    row = {"repo": "a", "mode": "observe", "unavailable_sources": [], "perf_values": {}}
    head, rule, body = scorecard_lines({"scorecard": [row]})
    assert head.startswith("| Repo | Mode | Outside graph |")
    assert rule.count("---") == 19
    assert body.startswith("| a | observe | - | none |")


def test_weekly_observations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from agent_practice_sprawl.score_evidence import record_selection, record_wall

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    root = _repo(tmp_path, None)
    record_selection(root, True)
    record_selection(root, False)
    record_wall(root, [100.0, 200.0])
    data = {
        "extra": {
            "source_files": 8,
            "graph_files": 6,
            "claimed_test_lines": 25,
            "test_lines": 100,
        },
        "counts": {"module-cycles": {"a -> b": 1}},
    }
    row = scorecard_row("repo", root, parse_config(CONFIG), lambda _: _measured(data))
    assert row["gate_mean_ms"] == 150
    assert row["gate_variance_ms2"] == 2500
    assert row["graph_coverage_pct"] == 75
    assert row["claimed_test_lines_pct"] == 25
    assert row["selected_runs_pct"] == 50
    assert row["architecture_counts"] == {"module-cycles": 1}
