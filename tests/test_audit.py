"""Tests for per-language base standards and the read-only audit subcommand."""

from __future__ import annotations

import json
import subprocess
from typing import TYPE_CHECKING

from agent_practice_sprawl import cli
from agent_practice_sprawl.audit import run
from agent_practice_sprawl.config import Config, HardLimits, Module
from agent_practice_sprawl.config.model import Hygiene
from agent_practice_sprawl.modshape.standards import (
    LANGUAGE_STANDARDS,
    LanguageStandard,
    language_for_path,
)
from agent_practice_sprawl.readers.functions import FunctionMetric
from agent_practice_sprawl.readers.graph import FileEdge

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _init_git_repo(root: Path, files: dict[str, str]) -> None:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)


def _sample_config(
    *,
    modules: tuple[Module, ...] = (),
    cyclomatic_limit: int = 12,
    module_decision_limit: int | None = 350,
    folder_warn_files: int = 20,
    module_warn_lines: int = 2000,
    hard_max_module_lines: int = 2500,
) -> Config:
    return Config(
        mode="enforce",
        source=("**/*.py", "**/*.ts", "**/*.css"),
        tests=("tests/**",),
        modules=modules,
        cyclomatic_limit=cyclomatic_limit,
        warn_lines=800,
        dup_min_lines=12,
        rejected=(),
        boundaries=(),
        hygiene=Hygiene(
            require_files=(),
            pytest_timeout=False,
            max_unpushed_commits=None,
        ),
        module_decision_limit=module_decision_limit,
        folder_warn_files=folder_warn_files,
        module_warn_lines=module_warn_lines,
        hard_limits=HardLimits(hard_max_module_lines=hard_max_module_lines),
    )


def test_language_standards_and_language_for_path() -> None:
    assert set(LANGUAGE_STANDARDS) >= {
        "python",
        "typescript",
        "javascript",
        "rust",
        "cpp",
        "shell",
        "qml",
        "css",
    }
    py_std = LANGUAGE_STANDARDS["python"]
    assert isinstance(py_std, LanguageStandard)
    assert py_std.max_func_ccn == 12
    assert py_std.max_func_nloc == 60
    assert py_std.max_func_params == 6
    assert py_std.max_module_decisions == 350
    assert py_std.max_module_lines == 2500
    assert py_std.max_files_per_dir == 25
    assert LANGUAGE_STANDARDS["css"].max_func_ccn == 0

    assert language_for_path("src/app.py") == "python"
    assert language_for_path("web/index.tsx") == "typescript"
    assert language_for_path("web/util.mjs") == "javascript"
    assert language_for_path("crates/core/src/lib.rs") == "rust"
    assert language_for_path("native/engine.cpp") == "cpp"
    assert language_for_path("scripts/deploy.sh") == "shell"
    assert language_for_path("ui/Panel.qml") == "qml"
    assert language_for_path("ui/theme.css") == "css"
    assert language_for_path("README.md") is None


def test_config_looseness_detection(tmp_path: Path) -> None:
    _init_git_repo(tmp_path, {"pkg/a.py": "def f():\n    return 1\n"})
    strict_cfg = _sample_config(
        modules=(
            Module(
                name="pkg",
                paths=("pkg/**",),
                budget_lines=200,
                reason="test module reason for audit test",
            ),
        ),
        cyclomatic_limit=12,
        module_decision_limit=350,
        folder_warn_files=25,
    )
    strict_report = run.run_audit(tmp_path, strict_cfg, funcs=(), edges=())
    assert strict_report.config_looseness == ()

    loose_cfg = _sample_config(
        modules=(
            Module(
                name="pkg",
                paths=("pkg/**",),
                budget_lines=200,
                reason="test module reason for audit test",
            ),
        ),
        cyclomatic_limit=20,
        module_decision_limit=None,
        folder_warn_files=80,
        module_warn_lines=3000,
        hard_max_module_lines=4000,
    )
    loose_report = run.run_audit(tmp_path, loose_cfg, funcs=(), edges=())
    settings = {item.setting for item in loose_report.config_looseness}
    assert settings == {
        "growth.module_decision_limit",
        "growth.folder_warn_files",
        "growth.cyclomatic_limit",
        "growth.module_warn_lines",
        "hard_limits.hard_max_module_lines",
    }


def test_function_complexity_against_language_standards(tmp_path: Path) -> None:
    _init_git_repo(
        tmp_path,
        {
            "src/a.py": "def ok(): pass\n",
            "src/b.ts": "export function ok() {}\n",
            "src/c.css": "body { color: red; }\n",
        },
    )
    cfg = _sample_config(
        modules=(
            Module(
                name="src",
                paths=("src/**",),
                budget_lines=200,
                reason="test module reason for audit test",
            ),
        )
    )
    funcs = [
        FunctionMetric(
            path="src/a.py", name="clean", ccn=5, nloc=20, line=1, end_line=20, params=2
        ),
        FunctionMetric(
            path="src/a.py",
            name="complex_py",
            ccn=14,
            nloc=75,
            line=25,
            end_line=100,
            params=8,
        ),
        FunctionMetric(
            path="src/b.ts",
            name="ok_ts",
            ccn=14,
            nloc=70,
            line=1,
            end_line=70,
            params=4,
        ),
        FunctionMetric(
            path="src/b.ts",
            name="bad_ts",
            ccn=18,
            nloc=90,
            line=80,
            end_line=170,
            params=3,
        ),
        FunctionMetric(
            path="src/c.css",
            name="ignored_css",
            ccn=99,
            nloc=999,
            line=1,
            end_line=999,
            params=9,
        ),
    ]
    report = run.run_audit(tmp_path, cfg, funcs=funcs, edges=())
    names = [f.name for f in report.function_findings]
    assert names == ["bad_ts", "complex_py"]
    py_finding = next(f for f in report.function_findings if f.name == "complex_py")
    assert py_finding.language == "python"
    assert py_finding.reasons == ("ccn 14 > 12", "nloc 75 > 60", "params 8 > 6")


def test_integration_point_complexity_and_ranking(tmp_path: Path) -> None:
    _init_git_repo(
        tmp_path,
        {
            "a/a.py": "x = 1\n",
            "b/b.py": "x = 1\n",
            "c/c.py": "x = 1\n",
            "d/d.py": "x = 1\n",
            "hub/hub.py": "x = 1\n",
        },
    )
    cfg = _sample_config(
        modules=(
            Module(
                name="a",
                paths=("a/**",),
                budget_lines=100,
                reason="test module a for audit",
            ),
            Module(
                name="b",
                paths=("b/**",),
                budget_lines=100,
                reason="test module b for audit",
            ),
            Module(
                name="c",
                paths=("c/**",),
                budget_lines=100,
                reason="test module c for audit",
            ),
            Module(
                name="d",
                paths=("d/**",),
                budget_lines=100,
                reason="test module d for audit",
            ),
            Module(
                name="hub",
                paths=("hub/**",),
                budget_lines=100,
                reason="test module hub for audit",
            ),
        )
    )
    funcs = [
        FunctionMetric(
            path="hub/hub.py",
            name="work",
            ccn=61,
            nloc=40,
            line=1,
            end_line=40,
            params=2,
        ),
        FunctionMetric(
            path="a/a.py", name="call", ccn=51, nloc=30, line=1, end_line=30, params=1
        ),
    ]
    edges = [
        FileEdge(importer="a/a.py", imported="hub/hub.py"),
        FileEdge(importer="b/b.py", imported="hub/hub.py"),
        FileEdge(importer="hub/hub.py", imported="c/c.py"),
        FileEdge(importer="hub/hub.py", imported="d/d.py"),
    ]
    report = run.run_audit(tmp_path, cfg, funcs=funcs, edges=edges, top=5)
    assert len(report.integration_hotspots) == 1
    top_spot = report.integration_hotspots[0]
    assert top_spot.module == "hub"
    assert top_spot.fan_in == 2
    assert top_spot.fan_out == 2
    assert top_spot.boundary_edges == 4
    assert top_spot.decisions == 60
    assert top_spot.integration_score == 240
    assert top_spot.hub_pressure == 4
    assert any("hub" in rec for rec in report.recommendations)


def test_cli_audit_text_and_json_is_read_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _init_git_repo(
        tmp_path,
        {
            "agent-practice-sprawl.toml": (
                "[growth]\n"
                'mode = "enforce"\n'
                'source = ["**/*.py"]\n'
                'tests = ["tests/**"]\n'
                "cyclomatic_limit = 20\n"
                "\n"
                "[[module]]\n"
                'name = "pkg"\n'
                'paths = ["pkg/**"]\n'
                "budget_lines = 100\n"
                'reason = "test module reason for audit test"\n'
            ),
            "pkg/mod.py": "def fn(x):\n    return x\n",
        },
    )
    baseline_path = tmp_path / ".agent-practice-sprawl" / "baseline.json"
    baseline_path.parent.mkdir(parents=True)
    original_baseline = '{"version": 1}\n'
    baseline_path.write_text(original_baseline, encoding="utf-8")

    monkeypatch.setattr(
        run,
        "run_lizard",
        lambda _root, _paths: [
            FunctionMetric(
                path="pkg/mod.py",
                name="fn",
                ccn=15,
                nloc=20,
                line=1,
                end_line=20,
                params=1,
            )
        ],
    )
    monkeypatch.setattr(run, "collect_edges", lambda _r, _c, _s, _n: [])

    exit_text = cli.main(
        ["audit", "--root", str(tmp_path), "--format", "text", "--top", "5"]
    )
    assert exit_text == 0
    out_text = capsys.readouterr().out
    assert "Base-standards audit (read-only)" in out_text
    assert "pkg/mod.py:1 fn [python] (ccn 15 > 12)" in out_text

    exit_json = cli.main(
        ["audit", "--root", str(tmp_path), "--format", "json", "--top", "5"]
    )
    assert exit_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["languages"] == ["python"]
    assert len(payload["function_findings"]) == 1
    assert payload["function_findings"][0]["name"] == "fn"
    assert baseline_path.read_text(encoding="utf-8") == original_baseline
