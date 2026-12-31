"""Deprecation attributes and their callers (plan 2026-12-18-cycle-scc-private-access, U7)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.privacy.deprecations import (
    deprecated_callers,
    deprecation_counts,
    shims_without_deprecation,
)
from agent_practice_sprawl.readers.astgrep import ASTGREP_ENV, SGCONFIG, run_astgrep
from agent_practice_sprawl.readers.matches import Match
from agent_practice_sprawl.readers.tool_result import ToolResult

SAMPLE = Path(__file__).parents[1] / "fixtures" / "deprecation-sample"
ast_grep_needed = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


FILES = ["own/pkg/core.py", "own/lib.ts", "own/lib.rs", "own/util.hpp", "user/use.py"]


def config() -> Config:
    def module(name: str) -> str:
        return (
            f'[[module]]\nname = "{name}"\npaths = ["{name}/**"]\ntests = ["tests/{name}/**"]\n'
            f'budget_lines = 100\nreason = "r"\nowns = "The {name} job."\n'
        )

    return parse_config("[growth]\n" + module("own") + module("user"))


def py_old() -> Match:
    return Match("privacy-deprecated-python", "own/pkg/core.py", 5, {"NAME": "old"})


def py_import(path: str, names: str) -> Match:
    return Match("import-python", path, 1, {"M": "pkg.core", "NAMES": names})


def test_python_import_of_deprecated_name_counts() -> None:
    found = [py_old(), py_import("user/use.py", "old as legacy, new")]
    assert deprecated_callers(found, config(), FILES, []) == {"own: old": 1}


def test_same_module_and_own_test_callers_are_ignored() -> None:
    tests = ["tests/own/test_core.py"]
    found = [
        py_old(),
        py_import("own/other.py", "old"),
        py_import("tests/own/test_core.py", "old"),
    ]
    assert deprecated_callers(found, config(), [*FILES, "own/other.py"], tests) == {}


def test_symbol_owned_by_a_catch_all_module_is_skipped() -> None:
    found = [
        Match("privacy-deprecated-python", "fixtures/pkg/core.py", 5, {"NAME": "old"}),
        Match("import-python", "user/use.py", 1, {"M": "pkg.core", "NAMES": "old"}),
    ]
    files = ["fixtures/pkg/core.py", "user/use.py"]
    assert deprecated_callers(found, config(), files, []) == {}


def test_ts_rust_and_cpp_callers_count_across_modules() -> None:
    found = [
        Match("privacy-deprecated-ts", "own/lib.ts", 2, {"NAME": "stale"}),
        Match(
            "privacy-ts-import", "user/app.ts", 1, {"NAME": "stale", "M": "../own/lib"}
        ),
        Match(
            "privacy-ts-import", "user/app.ts", 1, {"NAME": "fresh", "M": "../own/lib"}
        ),
        Match("privacy-deprecated-rust", "own/lib.rs", 2, {"NAME": "stale_rs"}),
        Match("import-rust", "user/main.rs", 1, {"M": "own::lib::{stale_rs, x}"}),
        Match("privacy-deprecated-cpp", "own/util.hpp", 1, {"NAME": "stale_cpp"}),
        Match("privacy-cpp-call", "user/main.cpp", 3, {"NAME": "stale_cpp"}),
        Match("privacy-cpp-call", "user/main.cpp", 4, {"NAME": "stale_cpp"}),
        Match("privacy-cpp-call", "user/main.cpp", 4, {"NAME": "fresh_cpp"}),
    ]
    assert deprecated_callers(found, config(), FILES, []) == {
        "own: stale": 1,
        "own: stale_cpp": 2,
        "own: stale_rs": 1,
    }


def test_shim_with_header_marker_and_no_attribute_is_reported() -> None:
    found = [
        Match("arch-compat-marker-python", "a.py", 1, {}),
        Match("arch-statement-python", "a.py", 2, {}),
        Match("arch-compat-marker-python", "b.py", 1, {}),
        Match("privacy-deprecated-python", "b.py", 3, {"NAME": "f"}),
        Match("arch-statement-python", "c.py", 1, {}),
        Match("arch-compat-marker-python", "c.py", 9, {}),
        Match("arch-compat-marker-ts", "skipped.ts", 1, {}),
    ]
    files = ["a.py", "b.py", "c.py"]
    assert shims_without_deprecation(found, files) == {"a.py": 1}


@ast_grep_needed
def test_rules_find_each_language_in_the_fixture() -> None:
    paths = sorted(str(p.relative_to(SAMPLE)) for p in SAMPLE.rglob("*") if p.is_file())
    found = run_astgrep(SAMPLE, paths, SGCONFIG)
    assert not isinstance(found, ToolResult)
    tests = [p for p in paths if p.startswith("tests/")]
    files = [p for p in paths if p not in tests]
    assert deprecation_counts(found, config(), files, tests) == {
        "deprecated-callers": {
            "own: old_api": 1,
            "own: stale": 1,
            "own: stale_cpp": 1,
            "own: stale_rs": 1,
        },
        "shim-without-deprecation": {"own/pkg/compat.py": 1},
    }
