from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.readers.functions import FunctionMetric
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.smells import Tally
from agent_practice_sprawl.smells.catalogue import load_catalogue, rule_index
from agent_practice_sprawl.smells.python import python_smells
from agent_practice_sprawl.smells.ruff import smell_for_code

if TYPE_CHECKING:
    import pytest
    from agent_practice_sprawl.smells.entries import Smell

PLUGIN = Path(__file__).resolve().parents[2]
CATALOGUE = PLUGIN / "rules" / "smells" / "catalogue.toml"
FAKE = Path(__file__).parents[1] / "fixtures" / "fake_smell_tool.py"
SOURCE = """import time


async def wait():
    time.sleep(1)


def gather(items):
    out = []
    for item in items:
        out.append(item)
    return out
"""
FUNCS = [
    FunctionMetric("a.py", "wait", 4, 1, 4, 5),
    FunctionMetric("a.py", "gather", 8, 1, 8, 12),
]


def finding(code: str, row: int) -> dict[str, object]:
    return {
        "code": code,
        "filename": "a.py",
        "location": {"row": row, "column": 1},
    }


def run_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, findings: list[dict[str, object]]
) -> dict[str, dict[str, int]]:
    (tmp_path / "a.py").write_text(SOURCE, encoding="utf-8")
    report = tmp_path / "ruff.json"
    report.write_text(json.dumps(findings), encoding="utf-8")
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_RUFF", f"{sys.executable} {FAKE} {report} - 1"
    )
    cat: dict[str, Smell] = load_catalogue(CATALOGUE, parse_config("[growth]\n"))
    result = python_smells(tmp_path, ["a.py"], cat, Tally(FUNCS, (), cat))
    assert not isinstance(result, ToolResult), result.error
    return result


def test_blocking_sleep_in_async_is_smell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    counts = run_with(tmp_path, monkeypatch, [finding("ASYNC251", 5)])
    assert counts["smell-async"] == {"a.py::wait": 1}


def test_perf_and_furb_are_reported_under_their_sections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    counts = run_with(
        tmp_path, monkeypatch, [finding("PERF401", 11), finding("FURB118", 12)]
    )
    assert counts["smell-perf"] == {"a.py::gather": 1}
    assert counts["smell-furb"] == {"a.py::gather": 1}
    assert counts["smell-async"] == {}


def test_prefix_entries_are_warn_python_only() -> None:
    cat = load_catalogue(CATALOGUE, parse_config("[growth]\n"))
    index = rule_index(cat)
    for prefix in ("PERF", "FURB", "ASYNC"):
        smell = cat[prefix.lower()]
        assert index[("ruff", prefix)] == smell.id
        assert smell.severity == "warn"
        assert smell.kind == "code"
        assert smell.languages == {"python"}


def test_smell_for_code_matches_exact_before_prefix() -> None:
    rules = {"S110": "swallowed-exception", "PERF": "perf", "PERF4": "other"}
    assert smell_for_code(rules, "S110") == "swallowed-exception"
    assert smell_for_code(rules, "PERF203") == "perf"
    assert smell_for_code(rules, "PERF401") == "other"
    assert smell_for_code(rules, "E501") is None
    assert smell_for_code(rules, "SIM110") is None
