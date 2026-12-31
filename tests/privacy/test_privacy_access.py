"""Cross-module private-symbol access (plan 2026-12-18-cycle-scc-private-access, U6)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.privacy.access import exempt, private_access
from agent_practice_sprawl.privacy.python_uses import python_file, python_index
from agent_practice_sprawl.readers.astgrep import ASTGREP_ENV, SGCONFIG, run_astgrep
from agent_practice_sprawl.readers.matches import Match
from agent_practice_sprawl.readers.tool_result import ToolResult

SAMPLE = Path(__file__).parents[1] / "fixtures" / "privacy-sample"
ast_grep_needed = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


def config(user_extra: str = "", head: str = "") -> Config:
    def module(name: str, extra: str = "") -> str:
        return (
            f'[[module]]\nname = "{name}"\npaths = ["{name}/**"]\ntests = ["tests/{name}/**"]\n'
            f'budget_lines = 100\nreason = "r"\nowns = "The {name} job."\n{extra}'
        )

    return parse_config(
        "[growth]\n" + head + module("own") + module("user", user_extra)
    )


def py_import(path: str, module: str, names: str | None = None) -> Match:
    captures = {"M": module} if names is None else {"M": module, "NAMES": names}
    return Match("import-python", path, 1, captures)


FILES = ["own/pkg/core.py", "own/lib.ts", "own/lib.rs", "own/util.hpp", "user/use.py"]


def test_python_from_import_of_private_name_counts() -> None:
    found = [py_import("user/use.py", "pkg.core", "_helper, public")]
    assert private_access(found, config(), FILES, []) == {
        "user -> own: pkg.core._helper": 1
    }


def test_a_dunder_name_is_public() -> None:
    names = "__version__, __all__ as names, __mangled, _helper"
    found = [py_import("user/use.py", "pkg.core", names)]
    assert private_access(found, config(), FILES, []) == {
        "user -> own: pkg.core.__mangled": 1,
        "user -> own: pkg.core._helper": 1,
    }


def test_python_attribute_read_through_bound_module_counts() -> None:
    found = [
        py_import("user/use.py", "pkg", "core"),
        Match(
            "privacy-python-attr", "user/use.py", 4, {"OBJ": "core", "ATTR": "_helper"}
        ),
        Match("privacy-python-attr", "user/use.py", 5, {"OBJ": "other", "ATTR": "_x"}),
    ]
    assert private_access(found, config(), FILES, []) == {
        "user -> own: pkg.core._helper": 1
    }


def test_private_prefixes_setting_is_honored() -> None:
    found = [py_import("user/use.py", "pkg.core", "_helper")]
    cfg = config(head='[privacy]\nprivate_prefixes = ["__"]\n')
    assert private_access(found, cfg, FILES, []) == {}


def test_same_module_use_is_ignored() -> None:
    found = [py_import("own/other.py", "pkg.core", "_helper")]
    assert private_access(found, config(), [*FILES, "own/other.py"], []) == {}


def test_test_file_of_owner_module_is_exempt() -> None:
    found = [py_import("tests/own/test_core.py", "pkg.core", "_helper")]
    assert private_access(found, config(), FILES, ["tests/own/test_core.py"]) == {}


@pytest.mark.parametrize(
    ("user", "owner"),
    [
        ("pkg.hook", "pkg.hook"),
        ("tests", "pkg.hook"),
        ("tests.hook", "pkg.hook"),
        ("tests.pkg.hook", "pkg.hook"),
        ("tests.checks.sources", "pkg.checks"),
    ],
)
def test_owner_and_its_named_test_module_are_exempt(user: str, owner: str) -> None:
    assert exempt(user, owner)


@pytest.mark.parametrize(
    ("user", "owner"),
    [
        ("tests.diffsize", "pkg.hook"),
        ("tests.portfolio_reuse", "pkg.portfolio_tools"),
        ("tests.cli", "pkg.readers"),
        ("testsx.hook", "pkg.hook"),
        ("other.hook", "pkg.hook"),
    ],
)
def test_other_modules_reaching_private_symbols_count(user: str, owner: str) -> None:
    assert not exempt(user, owner)


def test_named_test_module_reaching_another_module_still_counts() -> None:
    tests_module = (
        '[[module]]\nname = "tests.user"\npaths = ["tests/user/**"]\n'
        'budget_lines = 100\nreason = "r"\nowns = "Tests user."\n'
    )
    cfg = parse_config(
        "[growth]\n"
        + tests_module
        + '[[module]]\nname = "own"\npaths = ["own/**"]\nbudget_lines = 100\n'
        + 'reason = "r"\nowns = "The own job."\n'
    )
    path = "tests/user/test_use.py"
    found = [py_import(path, "pkg.core", "_helper")]
    assert private_access(found, cfg, FILES, [path]) == {
        "tests.user -> own: pkg.core._helper": 1
    }


def test_ts_rust_and_cpp_uses_count_across_modules() -> None:
    found = [
        Match("privacy-ts-internal-export", "own/lib.ts", 2, {"NAME": "hidden"}),
        Match(
            "privacy-ts-import", "user/app.ts", 1, {"NAME": "hidden", "M": "../own/lib"}
        ),
        Match(
            "privacy-ts-import", "user/app.ts", 1, {"NAME": "shown", "M": "../own/lib"}
        ),
        Match("privacy-rust-hidden", "own/lib.rs", 2, {"NAME": "secret"}),
        Match("import-rust", "user/main.rs", 1, {"M": "own::lib::{secret, open}"}),
        Match(
            "privacy-cpp-namespace",
            "own/util.hpp",
            3,
            {"NAME": "helper", "NS": "detail"},
        ),
        Match(
            "privacy-cpp-detail", "user/main.cpp", 3, {"NAME": "helper", "NS": "detail"}
        ),
        Match(
            "privacy-cpp-detail", "user/main.cpp", 4, {"NAME": "helper", "NS": "impl"}
        ),
    ]
    assert private_access(found, config(), FILES, []) == {
        "user -> own: hidden": 1,
        "user -> own: helper": 1,
        "user -> own: secret": 1,
    }


def test_name_defined_in_two_modules_is_skipped() -> None:
    found = [
        Match("privacy-rust-hidden", "own/lib.rs", 2, {"NAME": "secret"}),
        Match("privacy-rust-hidden", "user/lib.rs", 2, {"NAME": "secret"}),
        Match("import-rust", "user/main.rs", 1, {"M": "own::lib::secret"}),
    ]
    assert private_access(found, config(), FILES, []) == {}


def test_symbol_owned_by_a_catch_all_module_is_skipped() -> None:
    found = [py_import("user/use.py", "pkg.loose", "_helper")]
    files = [*FILES, "fixtures/pkg/loose.py"]
    assert private_access(found, config(), files, []) == {}


def test_python_file_matches_whole_folder_suffixes_only() -> None:
    index = python_index(["a/pkg/core.py", "b/xpkg/core.py", "c/pkg/sub/__init__.py"])
    assert python_file("pkg.core", index) == "a/pkg/core.py"
    assert python_file("pkg.sub", index) == "c/pkg/sub/__init__.py"
    assert python_file("core", index) is None
    assert python_file("missing", index) is None


@ast_grep_needed
def test_rules_find_each_language_in_the_fixture() -> None:
    paths = sorted(str(p.relative_to(SAMPLE)) for p in SAMPLE.rglob("*") if p.is_file())
    found = run_astgrep(SAMPLE, paths, SGCONFIG)
    assert not isinstance(found, ToolResult)
    tests = [p for p in paths if p.startswith("tests/")]
    assert private_access(found, config(), paths, tests) == {
        "user -> own: helper": 1,
        "user -> own: hidden": 1,
        "user -> own: pkg.core._helper": 2,
        "user -> own: secret": 1,
    }
