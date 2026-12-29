"""Tests for guaranteed hard fail levels and per-language [hard_limits] overrides."""

from __future__ import annotations

import datetime
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline, Entry, save_baseline
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.config import Module, parse_config
from agent_practice_sprawl.config.model import ImportException, LanguageHardLimits
from agent_practice_sprawl.guardrails import (
    GuardrailError,
    check_accept_hard_limits,
    effective_hard_limit,
    hard_limit_findings,
    language_of,
)
from agent_practice_sprawl.records import Measurement
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

type GitRepo = Callable[[dict[str, str]], Path]

TODAY = datetime.date(2026, 12, 11)
EXP = datetime.date(2027, 3, 1)
REASON = "temporary crossing kept during module migration"


def _m(
    *,
    fn_metrics: dict[str, tuple[int, int]] | None = None,
    module_source_lines: dict[str, int] | None = None,
    module_exts: dict[str, list[str]] | None = None,
) -> Measurement:
    return Measurement(
        module_lines=dict(module_source_lines or {}),
        module_source_lines=dict(module_source_lines or {}),
        counts={
            "functions": {k: v[0] for k, v in (fn_metrics or {}).items() if v[0] > 15}
        },
        extra={},
        large_files={},
        unavailable={},
        sections_by_source={"lizard": ["functions"]},
        function_metrics=dict(fn_metrics or {}),
        module_source_exts=dict(module_exts or {}),
    )


def test_hard_limits_config_defaults_and_language_overrides() -> None:
    cfg = parse_config("[growth]\n")
    h = cfg.hard_limits
    assert (
        h.hard_max_cyclomatic,
        h.hard_max_function_lines,
        h.hard_max_module_lines,
        h.hard_max_exceptions,
        h.languages,
    ) == (30, 200, 2500, 10, {})

    custom = parse_config(
        """
[hard_limits]
hard_max_cyclomatic = 28
hard_max_function_lines = 180
hard_max_module_lines = 2200
hard_max_exceptions = 8

[hard_limits.languages.python]
hard_max_cyclomatic = 22
hard_max_function_lines = 120

[hard_limits.languages.shell]
hard_max_module_lines = 1000
"""
    )
    assert custom.hard_limits.languages["python"] == LanguageHardLimits(22, 120, None)
    assert custom.hard_limits.languages["bash"] == LanguageHardLimits(None, None, 1000)
    assert effective_hard_limit(
        custom.hard_limits, "hard_max_cyclomatic", "python"
    ) == (22, "python")
    assert effective_hard_limit(
        custom.hard_limits, "hard_max_module_lines", "python"
    ) == (2200, None)
    assert effective_hard_limit(custom.hard_limits, "hard_max_cyclomatic", "rust") == (
        28,
        None,
    )


def test_hard_limits_config_rejects_bad_values_and_section_override() -> None:
    with pytest.raises(ConfigError, match="hard-limit cannot be overridden"):
        _ = parse_config('[sections.hard-limit]\nseverity = "warn"\n')
    with pytest.raises(ConfigError, match="unknown key"):
        _ = parse_config("[hard_limits]\nbogus = 1\n")
    with pytest.raises(ConfigError, match="1 or more"):
        _ = parse_config("[hard_limits]\nhard_max_cyclomatic = 0\n")
    with pytest.raises(ConfigError, match="unknown key"):
        _ = parse_config("[hard_limits.languages.python]\nhard_max_exceptions = 5\n")
    with pytest.raises(ConfigError, match="duplicate language"):
        _ = parse_config(
            "[hard_limits.languages.bash]\nhard_max_cyclomatic = 20\n"
            "[hard_limits.languages.sh]\nhard_max_cyclomatic = 25\n"
        )


def test_language_of_maps_common_extensions() -> None:
    assert language_of("src/app.py") == "python"
    assert language_of("crates/core/src/lib.rs") == "rust"
    assert language_of("web/ui.tsx") == "typescript"
    assert language_of("scripts/install.sh") == "bash"
    assert language_of("README.md") is None


def test_hard_limits_fail_at_exact_boundaries_and_respect_language_overrides() -> None:
    cfg = parse_config(
        """
[growth]
mode = "enforce"

[hard_limits]
hard_max_cyclomatic = 30
hard_max_function_lines = 200
hard_max_module_lines = 2500
hard_max_exceptions = 2

[hard_limits.languages.python]
hard_max_cyclomatic = 20
hard_max_function_lines = 100
hard_max_module_lines = 1000

[hard_limits.languages.rust]
hard_max_cyclomatic = 40
"""
    )
    cfg = replace(
        cfg,
        modules=(
            Module("pymod", ("py/**",), 5000, "big budget cannot bypass hard limit"),
            Module("rsmod", ("rs/**",), 5000, "rust module"),
            Module("unassigned", (), 0, "skip"),
        ),
        exceptions=tuple(
            ImportException(f"a -> b : f{i}.py", REASON, TODAY, EXP) for i in range(3)
        ),
    )
    m = _m(
        fn_metrics={
            "py/ok.py::at_limit": (20, 100),
            "py/bad.py::over": (21, 101),
            "rs/ok.rs::complex_ok": (35, 200),
            "rs/bad.rs::too_long": (41, 201),
            "scripts/run.sh::main": (31, 50),
        },
        module_source_lines={"pymod": 1001, "rsmod": 2500, "unassigned": 9999},
        module_exts={"pymod": [".py"], "rsmod": [".rs"]},
    )
    found = hard_limit_findings(cfg, m)
    by_id = {f.identity: (f.severity, f.detail) for f in found}
    assert set(by_id) == {
        "cyclomatic:py/bad.py::over",
        "function-lines:py/bad.py::over",
        "cyclomatic:rs/bad.rs::too_long",
        "function-lines:rs/bad.rs::too_long",
        "cyclomatic:scripts/run.sh::main",
        "module-lines:pymod",
        "exceptions",
    }
    assert all(sev == "fail" for sev, _ in by_id.values())
    assert "(python)" in by_id["cyclomatic:py/bad.py::over"][1]
    assert "(rust)" in by_id["cyclomatic:rs/bad.rs::too_long"][1]
    assert "(python)" in by_id["module-lines:pymod"][1]


def test_accept_refuses_above_hard_limits() -> None:
    cfg = parse_config(
        "[growth]\nmode = 'enforce'\n[hard_limits.languages.python]\nhard_max_cyclomatic = 25\nhard_max_function_lines = 120\n"
    )
    m = _m(
        fn_metrics={
            "src/a.py::high_ccn": (26, 50),
            "src/a.py::long_fn": (18, 121),
            "src/a.py::ok": (25, 120),
        }
    )

    with pytest.raises(GuardrailError, match="un-overridable ceilings"):
        check_accept_hard_limits(
            cfg, m, "hard-limit", ["cyclomatic:src/a.py::high_ccn"], GuardrailError
        )
    with pytest.raises(GuardrailError, match="hard_max_cyclomatic 25"):
        check_accept_hard_limits(
            cfg, m, "functions", ["src/a.py::high_ccn"], GuardrailError
        )
    with pytest.raises(GuardrailError, match="hard_max_function_lines 120"):
        check_accept_hard_limits(
            cfg, m, "functions", ["src/a.py::long_fn"], GuardrailError
        )
    # Exactly at the hard ceiling is allowed to be accepted.
    check_accept_hard_limits(cfg, m, "functions", ["src/a.py::ok"], GuardrailError)


def test_hard_limit_cannot_be_bypassed_by_baseline_or_budget_cli(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = git_repo(
        {
            "AGENTS.md": "# a\n",
            "src/a.py": "x = 1\n" * 60,
            "agent-practice-sprawl.toml": """
[growth]
mode = "enforce"

[hard_limits]
hard_max_cyclomatic = 30
hard_max_function_lines = 200
hard_max_module_lines = 50
hard_max_exceptions = 10

[[module]]
name = "src"
paths = ["src/**"]
budget_lines = 5000
reason = "huge budget must not bypass hard limit"
""",
        }
    )
    # Even if functions/src/a.py::huge is already accepted in baseline.json, hard-limit still FAILS!
    save_baseline(
        root,
        Baseline(
            sections={
                "functions": {
                    "src/a.py::huge": Entry(
                        35,
                        "already recorded in baseline earlier",
                        datetime.date.today().isoformat(),
                        (
                            datetime.date.today() + datetime.timedelta(days=30)
                        ).isoformat(),
                    )
                }
            }
        ),
    )
    lizard = tmp_path / "lizard.csv"
    lizard.write_text(
        '210,35,500,1,210,"huge@1-210@src/a.py","src/a.py","huge","huge()",1,210\n',
        encoding="utf-8",
    )
    fake = tmp_path / "fake.py"
    fake.write_text(
        f"#!/usr/bin/env python3\nimport pathlib, sys\nsys.stdout.write(pathlib.Path({str(lizard)!r}).read_text())\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", str(fake))
    for name in ("JSCPD", "GRIMP", "DEPCRUISE", "RUFF", "PYDOCLINT", "COMPLEXIPY"):
        monkeypatch.setenv(f"AGENT_PRACTICE_SPRAWL_{name}", "/nonexistent")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", "true")

    code = main(["check", "--root", str(root), "--no-update"])
    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL hard-limit cyclomatic:src/a.py::huge" in out
    assert "FAIL hard-limit function-lines:src/a.py::huge" in out
    assert "FAIL hard-limit module-lines:src" in out

    # CLI accept refuses both functions above hard ceiling and hard-limit directly.
    code_fn = main(
        [
            "accept",
            "functions",
            "src/a.py::huge",
            "--reason",
            "attempting to bypass hard ceiling fails",
            "--root",
            str(root),
        ]
    )
    err_fn = capsys.readouterr().err
    assert code_fn == 2
    assert "hard_max_cyclomatic" in err_fn

    code_hl = main(
        [
            "accept",
            "hard-limit",
            "module-lines:src",
            "--reason",
            "attempting to accept hard limit directly",
            "--root",
            str(root),
        ]
    )
    err_hl = capsys.readouterr().err
    assert code_hl == 2
    assert "un-overridable" in err_hl

    # In observe mode (committed as observe), hard-limit still reports FAIL but exits 0.
    (root / "agent-practice-sprawl.toml").write_text(
        (root / "agent-practice-sprawl.toml")
        .read_text(encoding="utf-8")
        .replace('mode = "enforce"', 'mode = "observe"'),
        encoding="utf-8",
    )
    import subprocess

    subprocess.run(
        ["git", "commit", "-qam", "observe"], cwd=root, check=True, capture_output=True
    )
    code_obs = main(["check", "--root", str(root), "--no-update"])
    out_obs = capsys.readouterr().out
    assert code_obs == 0
    assert "FAIL hard-limit cyclomatic:src/a.py::huge" in out_obs
    assert "(observe: not blocking)" in out_obs
