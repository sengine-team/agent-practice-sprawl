"""Tests for the module-weight (decision and test code-line) limit."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.baseline import Baseline, Entry
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.modshape.weight import (
    MODULE_WEIGHT,
    TEST_LINE_LIMIT,
    module_weight,
    weight_detail,
)
from agent_practice_sprawl.ratchet.update import improve
from agent_practice_sprawl.readers.functions import FunctionMetric
from agent_practice_sprawl.records import Measurement
from agent_practice_sprawl.weakening.config_diff import config_weakenings

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

BASE_TOML = """
[growth]
mode = "enforce"
{growth_extra}

[[module]]
name = "core"
paths = ["src/core/**"]
budget_lines = 5000
reason = "Core module for testing decision limits."

[[module]]
name = "tests.core"
paths = []
tests = ["tests/core/**"]
budget_lines = 5000
reason = "Tests for core module."

[[module]]
name = "tests"
paths = []
tests = ["tests/**"]
budget_lines = 5000
reason = "Catch-all tests module."
"""


def _cfg(growth_extra: str = ""):
    return parse_config(BASE_TOML.format(growth_extra=growth_extra))


def _fn(path: str, name: str, ccn: int) -> FunctionMetric:
    return FunctionMetric(path=path, name=name, ccn=ccn, nloc=10, line=1, end_line=10)


def test_unset_by_default(tmp_path: Path) -> None:
    cfg = _cfg()
    assert cfg.module_decision_limit is None
    funcs = [_fn("src/core/a.py", "f", 500)]
    assert module_weight(tmp_path, cfg, funcs, ["src/core/a.py"], []) == {}


def test_source_decisions_mixed_languages_and_non_code_zero(tmp_path: Path) -> None:
    (tmp_path / "src/core").mkdir(parents=True)
    # 12 nonblank lines -> 3 decisions; blank lines ignored
    (tmp_path / "src/core/run.sh").write_text(
        "\n".join(f"echo {i}" for i in range(12)) + "\n\n\n", encoding="utf-8"
    )
    # 8 nonblank lines -> 2 decisions
    (tmp_path / "src/core/ui.qml").write_text(
        "\n".join(f"Item {{ id: i{i} }}" for i in range(8)) + "\n", encoding="utf-8"
    )
    # CSS, HTML, data files count 0 decisions
    (tmp_path / "src/core/style.css").write_text(
        "\n".join(f".c{i} {{ color: red; }}" for i in range(100)) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "src/core/index.html").write_text(
        "\n".join(f"<p>{i}</p>" for i in range(100)) + "\n", encoding="utf-8"
    )
    (tmp_path / "src/core/data.json").write_text(
        "\n".join(f'"{i}": {i},' for i in range(100)) + "\n", encoding="utf-8"
    )
    cfg = _cfg("module_decision_limit = 10")
    source_files = [
        "src/core/a.py",
        "src/core/run.sh",
        "src/core/ui.qml",
        "src/core/style.css",
        "src/core/index.html",
        "src/core/data.json",
        "src/other/loose.py",
    ]
    # a.py: (5-1) + (3-1) = 6; run.sh: 3; ui.qml: 2 => total 11 (> 10).
    # loose.py is unassigned and skipped.
    funcs = [
        _fn("src/core/a.py", "f1", 5),
        _fn("src/core/a.py", "f2", 3),
        _fn("src/other/loose.py", "big", 100),
    ]
    counts = module_weight(tmp_path, cfg, funcs, source_files, [])
    assert counts == {"core": 11}


def test_test_module_counts_only_programming_language_lines(tmp_path: Path) -> None:
    (tmp_path / "tests/core").mkdir(parents=True)
    # 2000 lines of Python + 3000 lines of JSON fixture -> only 2000 counted (under 2500)
    (tmp_path / "tests/core/test_a.py").write_text(
        "\n".join("x = 1" for _ in range(2000)) + "\n", encoding="utf-8"
    )
    (tmp_path / "tests/core/fixture.json").write_text(
        "\n".join('{"a": 1}' for _ in range(3000)) + "\n", encoding="utf-8"
    )
    cfg = _cfg("module_decision_limit = 350")
    test_files = ["tests/core/test_a.py", "tests/core/fixture.json"]
    assert module_weight(tmp_path, cfg, [], [], test_files) == {}

    # Adding 501 more Python lines pushes tests.core to 2501 (> 2500)
    (tmp_path / "tests/core/test_b.py").write_text(
        "\n".join("y = 2" for _ in range(501)) + "\n", encoding="utf-8"
    )
    counts = module_weight(tmp_path, cfg, [], [], [*test_files, "tests/core/test_b.py"])
    assert counts == {"tests.core": TEST_LINE_LIMIT + 1}


def test_baseline_may_stay_not_grow_and_tightens_on_shrink() -> None:
    cfg = _cfg(
        "module_decision_limit = 350\n[sections.module-weight]\nseverity = 'fail'"
    )
    base = Baseline(sections={MODULE_WEIGHT: {"core": Entry(value=400)}})

    def _measure(val: int) -> Measurement:
        return Measurement(
            module_lines={},
            module_source_lines={},
            counts={MODULE_WEIGHT: {"core": val}},
            extra={},
            large_files={},
            unavailable={},
            sections_by_source={MODULE_WEIGHT: [MODULE_WEIGHT]},
        )

    # Same value -> no findings
    assert compare(_measure(400), base, cfg) == []
    # Growth -> fail finding with decision detail
    findings = compare(_measure(401), base, cfg)
    assert len(findings) == 1
    assert findings[0].kind == MODULE_WEIGHT
    assert findings[0].severity == "fail"
    assert "401 decisions (baseline 400, limit 350)" in findings[0].detail
    # Shrink -> baseline tightens
    tightened = improve(base, _measure(380))
    assert tightened.sections[MODULE_WEIGHT]["core"].value == 380


def test_weight_detail_for_test_module() -> None:
    cfg = _cfg("module_decision_limit = 350")
    detail = weight_detail(MODULE_WEIGHT, "tests.core", 2600, "2500", cfg)
    assert detail is not None
    assert "2600 test code lines (baseline 2500, limit 2500)" in detail


def test_config_diff_detects_raising_or_removing_limit() -> None:
    head_text = BASE_TOML.format(growth_extra="module_decision_limit = 350")
    raised_text = BASE_TOML.format(growth_extra="module_decision_limit = 400")
    removed_text = BASE_TOML.format(growth_extra="")
    lowered_text = BASE_TOML.format(growth_extra="module_decision_limit = 300")
    head = parse_config(head_text)
    raised = parse_config(raised_text)
    removed = parse_config(removed_text)
    lowered = parse_config(lowered_text)

    w_raised = config_weakenings(head, raised, head_text, raised_text)[0]
    assert any(
        w.identity == "growth.module_decision_limit" and w.after == "400"
        for w in w_raised
    )

    w_removed = config_weakenings(head, removed, head_text, removed_text)[0]
    assert any(
        w.identity == "growth.module_decision_limit" and w.after == "unset"
        for w in w_removed
    )

    w_lowered = config_weakenings(head, lowered, head_text, lowered_text)[0]
    assert not any(w.identity == "growth.module_decision_limit" for w in w_lowered)


def test_cli_accept_refuses_module_weight(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "agent-practice-sprawl.toml").write_text(
        BASE_TOML.format(growth_extra="module_decision_limit = 350"), encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    rc = main(
        ["accept", MODULE_WEIGHT, "core", "--reason", "trying to accept module weight"]
    )
    assert rc != 0
    assert "module-weight cannot be accepted" in capsys.readouterr().err
