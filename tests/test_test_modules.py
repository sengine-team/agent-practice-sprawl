"""init seeds one ``tests.<module>`` per source module."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from agent_practice_sprawl.cli import main
from agent_practice_sprawl.config import load_config, parse_config
from agent_practice_sprawl.files import TEST_GLOBS
from agent_practice_sprawl.init.path_scope import PathScope
from agent_practice_sprawl.init.proposal import ProposedModule, propose
from agent_practice_sprawl.init.scaffold import agent_practice_sprawl_toml
from agent_practice_sprawl.init.testing import propose_test_modules
from agent_practice_sprawl.lines import module_of_test

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest

    type GitRepo = Callable[[dict[str, str]], Path]

MODULES = (
    ProposedModule(
        "core", ("src/core/**",), ("src/core/config.py", "src/core/util.py")
    ),
    ProposedModule("web", ("src/web/**",), ("src/web/server.py", "src/web/util.py")),
)


def claimed(tests: list[str]) -> dict[str, list[str]]:
    return {t.name: sorted(t.files) for t in propose_test_modules(MODULES, tests)}


def test_test_folder_mirroring_a_source_folder_goes_to_that_module() -> None:
    found = claimed(["tests/web/test_a.py", "tests/web/test_b.py"])
    assert found == {"tests.web": ["tests/web/test_a.py", "tests/web/test_b.py"]}


def test_stem_match_covers_every_test_naming_style() -> None:
    found = claimed(
        [
            "tests/test_config.py",
            "tests/server_test.py",
            "ui/config.test.ts",
            "ui/server.spec.ts",
        ]
    )
    assert found == {
        "tests.core": ["tests/test_config.py", "ui/config.test.ts"],
        "tests.web": ["tests/server_test.py", "ui/server.spec.ts"],
    }


def test_mirror_folder_beats_stem() -> None:
    assert claimed(["tests/web/test_config.py"]) == {
        "tests.web": ["tests/web/test_config.py"]
    }


def test_a_test_folder_inside_a_source_folder_belongs_to_that_module() -> None:
    assert claimed(["src/core/tests/test_x.py"]) == {
        "tests.core": ["src/core/tests/test_x.py"]
    }


def test_unmatched_and_ambiguous_files_are_left_for_the_catch_all() -> None:
    # ``util`` is in two modules, so the stem says nothing.
    assert (
        claimed(["tests/test_util.py", "tests/test_other.py", "tests/conftest.py"])
        == {}
    )


def test_globs_cover_a_whole_folder_only_when_it_is_all_one_module() -> None:
    mixed = propose_test_modules(
        MODULES, ["tests/web/a.py", "tests/web/b.py", "tests/test_config.py"]
    )
    by_name = {t.name: t.globs for t in mixed}
    assert by_name["tests.web"] == ("tests/web/**",)
    assert by_name["tests.core"] == ("tests/test_config.py",)


def layout_toml(
    tests: dict[str, int], today: date = date(2026, 12, 2)
) -> tuple[str, list[str]]:
    paths = ["core/config.py", "web/server.py"]
    layout = propose(paths, PathScope(), {}, TEST_GLOBS)
    from dataclasses import replace

    layout = replace(
        layout, test_modules=propose_test_modules(layout.modules, list(tests))
    )
    return agent_practice_sprawl_toml(
        layout, dict.fromkeys(paths, 10), today, tests
    ), paths


def test_scaffold_writes_a_budgeted_charter_light_test_module() -> None:
    text, _ = layout_toml({"tests/test_config.py": 100, "tests/test_zzz.py": 40})
    cfg = parse_config(text)
    by_name = {m.name: m for m in cfg.modules}
    mod = by_name["tests.core"]
    assert (mod.paths, mod.tests) == ((), ("tests/test_config.py",))
    assert mod.budget_lines == 115
    assert "2026-12-02" in mod.reason
    assert mod.owns == "Tests the core module."
    assert by_name["tests"].budget_lines == 46  # only the unmatched file, plus 15%
    assert module_of_test(cfg, "tests/test_config.py") == "tests.core"
    assert module_of_test(cfg, "tests/test_zzz.py") == "tests"


def test_budget_is_capped_at_the_module_limit_unless_already_over() -> None:
    text, _ = layout_toml({"tests/test_config.py": 1900})
    assert {m.name: m.budget_lines for m in parse_config(text).modules}[
        "tests.core"
    ] == 2000
    text, _ = layout_toml({"tests/test_config.py": 2500})
    assert {m.name: m.budget_lines for m in parse_config(text).modules}[
        "tests.core"
    ] == 2875


def test_init_without_matching_tests_is_unchanged() -> None:
    layout = propose(["src/a.py"], PathScope(), {}, TEST_GLOBS)
    text = agent_practice_sprawl_toml(layout, {"src/a.py": 3}, date(2026, 12, 2))
    assert "tests." not in text


def test_init_end_to_end_keeps_check_green(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    files = {f"{pkg}/{name}.py": "x = 1\n" for pkg in ("core", "web") for name in "abc"}
    files["tests/core/test_one.py"] = "t = 1\n" * 10
    files["tests/test_web_misc.py"] = "t = 1\n" * 4
    files["tests/test_a.py"] = "t = 1\n" * 6
    root = git_repo(files)
    assert main(["init", "--root", str(root)]) == 0
    capsys.readouterr()
    cfg = load_config(root)
    names = [m.name for m in cfg.modules]
    assert names[0] == "tests"
    assert "tests.core" in names
    assert module_of_test(cfg, "tests/core/test_one.py") == "tests.core"
    code = main(["check", "--root", str(root)])
    out = capsys.readouterr().out
    assert code == 0, out
    # Hygiene and charter notes about the tiny sample repo are not the point.
    assert "module-budget" not in out
    assert not any("tests" in line for line in out.splitlines() if "WARN" in line)
