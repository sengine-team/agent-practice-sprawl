"""Size warnings: large test files, large modules, and their config keys."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline
from agent_practice_sprawl.checks.measurement import measure, measurement_to_json
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.lines import large_modules
from agent_practice_sprawl.records import Measurement
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from agent_practice_sprawl.config import Config

MODULES = (
    '[[module]]\nname = "core"\npaths = ["src/**"]\nbudget_lines = 99999\nreason = "five words of good reason"\n'
    '[[module]]\nname = "tests.core"\npaths = []\ntests = ["tests/test_core*"]\n'
    'budget_lines = 99999\nreason = "five words of good reason"\n'
    '[[module]]\nname = "tests"\npaths = ["tests/**"]\nbudget_lines = 99999\n'
    'reason = "five words of good reason"\n'
    '[[module]]\nname = "unassigned"\npaths = []\nbudget_lines = 99999\n'
    'reason = "five words of good reason"\n'
)


def cfg_of(growth: str = "", extra: str = "") -> Config:
    return parse_config(f'[growth]\ntests = ["tests/**"]\n{growth}\n{extra}')


def measurement(
    *,
    module_lines: dict[str, int] | None = None,
    module_source_lines: dict[str, int] | None = None,
    large_test_files: dict[str, int] | None = None,
) -> Measurement:
    return Measurement(
        module_lines=module_lines or {},
        counts={},
        extra={},
        large_files={},
        unavailable={},
        sections_by_source={},
        module_source_lines=module_source_lines or {},
        large_test_files=large_test_files or {},
    )


def write(root: Path, name: str, count: int) -> None:
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("".join(f"x{i} = {i}\n" for i in range(count)), encoding="utf-8")


def test_new_keys_default_to_two_thousand() -> None:
    cfg = cfg_of()
    assert cfg.test_warn_lines == 2000
    assert cfg.module_warn_lines == 2000
    assert cfg.warn_lines == 800


def test_new_keys_are_read() -> None:
    cfg = cfg_of("test_warn_lines = 50\nmodule_warn_lines = 70\n")
    assert (cfg.test_warn_lines, cfg.module_warn_lines) == (50, 70)


@pytest.mark.parametrize("key", ["test_warn_lines", "module_warn_lines"])
@pytest.mark.parametrize("bad", ["true", '"many"', "1.5"])
def test_new_keys_reject_a_wrong_type(key: str, bad: str) -> None:
    with pytest.raises(ConfigError, match=key):
        cfg_of(f"{key} = {bad}\n")


def test_test_file_over_the_limit_warns_and_names_the_threshold() -> None:
    m = measurement(large_test_files={"tests/test_big.py": 2150})
    assert compare(m, Baseline({}), cfg_of()) == [
        Finding(
            "large-file",
            "tests/test_big.py",
            "2150 lines (test file, warn above 2000)",
            "warn",
        )
    ]


def test_test_file_threshold_comes_from_the_config() -> None:
    m = measurement(large_test_files={"tests/test_big.py": 60})
    found = compare(m, Baseline({}), cfg_of("test_warn_lines = 50\n"))
    assert [f.detail for f in found] == ["60 lines (test file, warn above 50)"]


def test_large_modules_splits_source_from_test_lines() -> None:
    cfg = cfg_of(extra=MODULES)
    totals = {"core": 2600, "tests.core": 2100, "tests": 10, "unassigned": 9000}
    source = {"core": 2100, "tests.core": 0, "tests": 0, "unassigned": 9000}
    assert large_modules(cfg, totals, source) == {
        ("core", "source"): 2100,
        ("tests.core", "test"): 2100,
    }


def test_a_module_exactly_at_the_limit_is_not_large() -> None:
    cfg = cfg_of(extra=MODULES)
    assert large_modules(cfg, {"core": 2000}, {"core": 2000}) == {}


def test_attached_tests_do_not_hide_or_inflate_source_size() -> None:
    cfg = cfg_of(extra=MODULES)
    only_tests_big = large_modules(cfg, {"core": 2500}, {"core": 100})
    assert only_tests_big == {("core", "test"): 2400}


def test_large_module_findings_say_what_to_split() -> None:
    m = measurement(
        module_lines={"core": 2100, "tests.core": 2100, "tests": 0, "unassigned": 5000},
        module_source_lines={"core": 2100, "tests.core": 0, "unassigned": 5000},
    )
    cfg = cfg_of(extra=MODULES)
    assert compare(m, Baseline({}), cfg) == [
        Finding(
            "large-module",
            "core",
            "2100 source lines (warn above 2000); split it into smaller modules",
            "warn",
        ),
        Finding(
            "large-module",
            "tests.core",
            "2100 test lines (warn above 2000); split it into smaller test modules",
            "warn",
        ),
    ]


def test_module_limit_comes_from_the_config() -> None:
    m = measurement(module_lines={"core": 120}, module_source_lines={"core": 120})
    found = compare(m, Baseline({}), cfg_of("module_warn_lines = 100\n", MODULES))
    assert [(f.kind, f.identity) for f in found] == [("large-module", "core")]


def test_measure_flags_big_test_files_and_skips_vendor(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"src/a.py": "x = 1\n"})
    write(root, "tests/test_big.py", 12)
    write(root, "tests/test_small.py", 3)
    write(root, "tests/vendor/test_lib.py", 12)
    cfg = cfg_of('test_warn_lines = 10\nvendor = ["tests/vendor/**"]\n')
    m = measure(root, cfg)
    assert m.large_test_files == {"tests/test_big.py": 12}
    assert m.large_files == {}


def test_measure_json_carries_large_test_files(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"src/a.py": "x = 1\n"})
    write(root, "tests/test_big.py", 12)
    m = measure(root, cfg_of("test_warn_lines = 10\n"))
    data = json.loads(json.dumps(measurement_to_json(m)))
    assert data["large_test_files"] == {"tests/test_big.py": 12}
    assert data["large_files"] == {}
    assert data["module_source_lines"] == m.module_source_lines


@pytest.mark.parametrize("key", ["folder_warn_files", "test_folder_warn_files"])
@pytest.mark.parametrize("value", ["-1", "true"])
def test_folder_limits_reject_invalid_values(key: str, value: str) -> None:
    with pytest.raises(ConfigError, match=key):
        cfg_of(f"{key} = {value}\n")


def test_wide_folder_counts_only_measured_direct_files(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {
        **{f"f{i}.py": "x = 1\n" for i in range(21)},
        **{f"exact/f{i}.py": "x = 1\n" for i in range(20)},
        **{f"exact/child/f{i}.py": "x = 1\n" for i in range(21)},
        "exact/__init__.py": '"""Package."""\n',
        "exact/gen.py": "x = 1\n",
        "exact/vendor.py": "x = 1\n",
        ".agent-practice-sprawl/example.py": "x = 1\n",
        ".gitignore": "exact/ignored.py\n",
    }
    root = git_repo(files)
    write(root, "exact/ignored.py", 1)
    cfg = cfg_of(
        'mode = "enforce"\nsource = ["**/*.py"]\n'
        'generated = ["exact/gen.py"]\nvendor = ["exact/vendor.py"]\n'
    )
    measured = measure(root, cfg, registry=())
    assert measurement_to_json(measured)["wide_folders"] == [
        {"folder": ".", "kind": "source", "files": 21, "limit": 20},
        {"folder": "exact/child", "kind": "source", "files": 21, "limit": 20},
    ]
    assert compare(measured, Baseline({}), cfg) == [
        Finding("wide-folder", folder, "21 source files (warn above 20)", "warn")
        for folder in (".", "exact/child")
    ]
    write(root, "exact/__init__.py", 1)
    assert [row["folder"] for row in measure(root, cfg, registry=()).wide_folders] == [
        ".",
        "exact",
        "exact/child",
    ]


@pytest.mark.parametrize(
    ("source_limit", "test_limit", "kinds"),
    [(20, 40, ["source", "test"]), (0, 40, ["test"]), (20, 0, ["source"]), (0, 0, [])],
)
def test_folder_limits_are_independent(
    git_repo: Callable[[dict[str, str]], Path],
    source_limit: int,
    test_limit: int,
    kinds: list[str],
) -> None:
    root = git_repo(
        {
            **{f"pkg/f{i}.py": "x = 1\n" for i in range(21)},
            **{f"pkg/test_{i}.py": "x = 1\n" for i in range(41)},
            **{f"tests/test_{i}.py": "x = 1\n" for i in range(40)},
            "tests/vendor.py": "x = 1\n",
            "tests/generated.py": "x = 1\n",
            "tests/__init__.py": "",
        }
    )
    cfg = parse_config(
        '[growth]\nsource = ["**/*.py"]\ntests = ["tests/**", "**/test_*.py"]\n'
        'generated = ["tests/generated.py"]\nvendor = ["tests/vendor.py"]\n'
        f"folder_warn_files = {source_limit}\ntest_folder_warn_files = {test_limit}\n"
    )
    measured = measure(root, cfg, registry=())
    expected = {
        "source": {"folder": "pkg", "kind": "source", "files": 21, "limit": 20},
        "test": {"folder": "pkg", "kind": "test", "files": 41, "limit": 40},
    }
    assert measured.wide_folders == [expected[kind] for kind in kinds]
    if "test" in kinds:
        assert Finding(
            "wide-folder", "pkg", "41 test files (test folder, warn above 40)", "warn"
        ) in compare(measured, Baseline({}), cfg)
