"""Path-to-module selection, one-hop consumers, and the three full-suite fallbacks."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from agent_practice_sprawl.config import Config, Hygiene, Module, load_config
from agent_practice_sprawl.testselect.command import pytest_files, render
from agent_practice_sprawl.testselect.select import select

if TYPE_CHECKING:
    from collections.abc import Sequence


def _cfg(*modules: Module) -> Config:
    return Config(
        mode="observe",
        source=("**",),
        tests=(),
        modules=modules,
        cyclomatic_limit=15,
        warn_lines=800,
        dup_min_lines=12,
        rejected=(),
        boundaries=(),
        hygiene=Hygiene(
            require_files=(), pytest_timeout=False, max_unpushed_commits=None
        ),
    )


def _module(
    name: str,
    *paths: str,
    tests: Sequence[str] = (),
    consumers: Sequence[str] | None = None,
) -> Module:
    return Module(
        name=name,
        paths=tuple(paths),
        budget_lines=0,
        reason="test",
        tests=tuple(tests),
        consumers=None if consumers is None else tuple(consumers),
    )


def _sample() -> Config:
    return _cfg(
        _module("core", "src/core/**", tests=("tests/core/**",), consumers=("api",)),
        _module(
            "api",
            "src/api/**",
            tests=("tests/api/**", "tests/core/**"),
            consumers=("cli",),
        ),
        _module("cli", "src/cli/**", tests=("tests/cli/**",)),
        _module("bare", "src/bare/**"),
    )


def test_maps_a_path_and_unions_one_hop_consumers() -> None:
    choice = select(_sample(), ["src/core/a.py"])
    assert choice.mode == "selected"
    assert choice.reason == ""
    assert choice.modules == ("core", "api")
    assert choice.tests == ("tests/core/**", "tests/api/**")


def test_consumers_of_consumers_are_left_out() -> None:
    choice = select(_sample(), ["src/core/a.py", "src/core/b.py"])
    assert "cli" not in choice.modules
    assert "tests/cli/**" not in choice.tests


def test_unmapped_path_uses_the_full_suite() -> None:
    choice = select(_sample(), ["src/core/a.py", "README.md"])
    assert (choice.mode, choice.reason, choice.tests) == (
        "full",
        "unmapped path: README.md",
        (),
    )


def test_changed_module_without_tests_uses_the_full_suite() -> None:
    choice = select(_sample(), ["src/bare/a.py"])
    assert (choice.mode, choice.reason, choice.tests) == (
        "full",
        "module without tests: bare",
        (),
    )


def test_consumer_without_tests_uses_the_full_suite() -> None:
    cfg = _cfg(
        _module("core", "src/core/**", tests=("tests/core/**",), consumers=("bare",)),
        _module("bare", "src/bare/**"),
    )
    choice = select(cfg, ["src/core/a.py"])
    assert choice.reason == "module without tests: bare"


def test_changed_manifest_wins_over_an_unmapped_path() -> None:
    choice = select(_sample(), ["./README.md", "agent-practice-sprawl.toml"])
    assert choice.reason == "changed agent-practice-sprawl.toml"
    assert choice.tests == ()


def test_empty_diff_selects_no_globs() -> None:
    choice = select(_sample(), ["", "  "])
    assert choice == select(_sample(), [])
    assert (choice.mode, choice.tests, choice.modules) == ("selected", (), ())


def test_duplicate_paths_keep_first_module_order() -> None:
    choice = select(_sample(), [r"src\api\a.py", "src/api/a.py", "src/core/a.py"])
    assert choice.modules == ("api", "core", "cli")
    assert choice.tests == ("tests/api/**", "tests/core/**", "tests/cli/**")


def test_untested_paths_select_nothing_unless_a_module_claims_them() -> None:
    cfg = replace(_sample(), untested=("docs/**", "tests/**"))
    assert select(cfg, ["docs/a.md"]) == select(cfg, [])
    assert select(cfg, ["docs/a.md", "src/cli/a.py"]).modules == ("cli",)
    assert select(cfg, ["tests/core/a.md"]).modules == ("core", "api")
    assert pytest_files(Path(), cfg, ["docs/a.md"], []) == (["none"], "")
    assert pytest_files(Path(), cfg, [], []) == ([], "empty change set")


def test_a_changed_test_file_leaves_source_consumers_out() -> None:
    assert select(_sample(), ["tests/core/test_a.py"]).modules == ("core",)
    assert select(_sample(), ["tests/core/helper.py"]).modules == ("core", "api")


def test_this_repo_keeps_files_that_tests_read_out_of_untested() -> None:
    cfg = load_config(Path(__file__).resolve().parents[2])
    read = ["README.md", "LICENSE", "VERSION", "skills/agent-practice-sprawl/SKILL.md"]
    assert all(select(cfg, [path]) != select(cfg, []) for path in read)


def test_pytest_runs_the_tests_that_import_a_changed_file(tmp_path: Path) -> None:
    files = {"tests/core/test_a.py": "", "tests/test_b.py": "from test_a import x\n"}
    files["tests/cli/test_c.py"] = "import test_b\n"
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    got = pytest_files(tmp_path, _sample(), ["tests/core/test_a.py"], list(files))
    assert got == (sorted(f"./{name}" for name in files), "")


def test_render_text_and_json() -> None:
    cfg = _sample()
    assert (
        render(cfg, ["src/core/a.py"], "text")
        == "selected\ntests/core/**\ntests/api/**\n"
    )
    payload = json.loads(render(cfg, ["README.md"], "json"))
    assert payload == {
        "mode": "full",
        "reason": "unmapped path: README.md",
        "tests": [],
        "modules": [],
    }
