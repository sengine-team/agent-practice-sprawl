from __future__ import annotations

import json
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.config import Config, Module, parse_config
from agent_practice_sprawl.config.model import Hygiene
from agent_practice_sprawl.readers import depcruise_graph, grimp_graph
from agent_practice_sprawl.readers.depcruise_graph import ts_file_edges
from agent_practice_sprawl.readers.graph import GRAPH_TIMEOUT, FileEdge, module_edges
from agent_practice_sprawl.readers.grimp_graph import (
    GRIMP_DEFAULT,
    graph_python_files,
    python_file_edges,
)
from agent_practice_sprawl.readers.package_coverage import python_packages
from agent_practice_sprawl.readers.packages import Package
from agent_practice_sprawl.readers.tool_result import ToolResult

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

FIXTURES = Path(__file__).parent / "fixtures"
FAKE_TOOL = f"{sys.executable} {FIXTURES / 'fake_tool.py'}"
PY_SAMPLE = FIXTURES / "graph_py_sample"
TS_SAMPLE = FIXTURES / "graph_ts_sample"


def make_cfg(
    *,
    tests: tuple[str, ...] = (),
    modules: tuple[Module, ...] = (),
    python_roots: tuple[str, ...] = (),
) -> Config:
    return Config(
        mode="observe",
        source=("**",),
        tests=tests,
        modules=modules,
        cyclomatic_limit=15,
        warn_lines=800,
        dup_min_lines=12,
        rejected=(),
        boundaries=(),
        hygiene=Hygiene(
            require_files=(), pytest_timeout=False, max_unpushed_commits=None
        ),
        python_roots=python_roots,
    )


def module(name: str, *paths: str) -> Module:
    return Module(name=name, paths=paths, budget_lines=0, reason="test")


SHOP_MODULES = (
    module("core", "src/shop/core.py", "src/shop/__init__.py"),
    module("api", "src/shop/api.py"),
    module("cli", "src/shop/cli.py"),
)


def sample_files(sample: Path) -> dict[str, str]:
    return {
        path.relative_to(sample).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(sample.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def use_fake(
    monkeypatch: pytest.MonkeyPatch, env_var: str, output: Path, **env: str
) -> None:
    monkeypatch.setenv(env_var, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(output))
    for key, value in env.items():
        monkeypatch.setenv(key, value)


def fixture_edges() -> list[FileEdge]:
    data = json.loads((FIXTURES / "grimp-edges.json").read_text(encoding="utf-8"))
    return sorted(FileEdge(importer=a, imported=b) for a, b in data["edges"])


@pytest.mark.parametrize(
    ("config", "expected"),
    [("", 15), ("[graph]\ntimeout_seconds = 30\n", 30)],
)
def test_graph_timeout_reaches_both_tools(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    config: str,
    expected: int,
) -> None:
    root = git_repo({**sample_files(PY_SAMPLE), **sample_files(TS_SAMPLE)})
    failed = ToolResult(ok=False, stdout="", error="timed out")
    calls: dict[str, float] = {}

    def run(
        env: str,
        _default: tuple[str, ...],
        _args: Sequence[str],
        _root: Path,
        timeout: float,
    ) -> ToolResult:
        calls[env] = timeout
        return failed

    monkeypatch.setattr(grimp_graph, "run_tool", run)
    monkeypatch.setattr(depcruise_graph, "run_tool", run)
    cfg = parse_config(config)
    assert python_file_edges(root, cfg) == failed
    assert ts_file_edges(root, cfg) == failed
    assert calls == {
        "AGENT_PRACTICE_SPRAWL_GRIMP": expected,
        "AGENT_PRACTICE_SPRAWL_DEPCRUISE": expected,
    }


def test_python_fixture_gives_cross_module_edge(
    git_repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = git_repo(sample_files(PY_SAMPLE))
    argv_file = root.parent / "argv.json"
    use_fake(
        monkeypatch,
        "AGENT_PRACTICE_SPRAWL_GRIMP",
        FIXTURES / "grimp-edges.json",
        FAKE_TOOL_ARGV=str(argv_file),
    )
    cfg = make_cfg(modules=SHOP_MODULES)
    edges = python_file_edges(root, cfg)
    assert edges == [
        FileEdge("src/shop/api.py", "src/shop/core.py"),
        FileEdge("src/shop/cli.py", "src/shop/api.py"),
        FileEdge("src/shop/cli.py", "src/shop/core.py"),
    ]
    assert json.loads(argv_file.read_text(encoding="utf-8")) == [
        "--package",
        "src",
        "shop",
    ]
    assert module_edges(edges, cfg) == {
        "api -> core : src/shop/core.py": ["src/shop/api.py"],
        "cli -> api : src/shop/api.py": ["src/shop/cli.py"],
        "cli -> core : src/shop/core.py": ["src/shop/cli.py"],
    }


def test_same_module_edge_ignored() -> None:
    cfg = make_cfg(modules=(module("shop", "src/shop/**"),))
    edges = [FileEdge("src/shop/cli.py", "src/shop/api.py")]
    assert module_edges(edges, cfg) == {}


def test_unassigned_module_takes_part() -> None:
    cfg = make_cfg(modules=(module("cli", "src/shop/cli.py"),))
    edges = [
        FileEdge("src/shop/cli.py", "src/shop/api.py"),
        FileEdge("src/shop/api.py", "src/shop/core.py"),
    ]
    assert module_edges(edges, cfg) == {
        "cli -> unassigned : src/shop/api.py": ["src/shop/cli.py"]
    }


def test_edges_outside_tracked_files_are_dropped(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    files = sample_files(PY_SAMPLE)
    files["src/shop/test_cli.py"] = "from shop import cli\n"
    root = git_repo(files)
    output = tmp_path / "edges.json"
    output.write_text(
        json.dumps(
            {
                "edges": [
                    ["src/shop/test_cli.py", "src/shop/cli.py"],
                    ["src/shop/cli.py", "src/shop/api.py"],
                    ["src/shop/cli.py", "src/shop/generated.py"],
                ]
            }
        )
    )
    use_fake(monkeypatch, "AGENT_PRACTICE_SPRAWL_GRIMP", output)
    cfg = make_cfg(tests=("**/test_*.py",))
    assert python_file_edges(root, cfg) == [
        FileEdge("src/shop/cli.py", "src/shop/api.py")
    ]
    assert python_file_edges(root, cfg, include_tests=True) == [
        FileEdge("src/shop/cli.py", "src/shop/api.py"),
        FileEdge("src/shop/test_cli.py", "src/shop/cli.py"),
    ]


def test_repo_root_is_source_root_without_src(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = git_repo(
        {
            "app/__init__.py": "",
            "app/a.py": "",
            "not-a-package/__init__.py": "",
            "loose/b.py": "",
        }
    )
    argv_file = tmp_path / "argv.json"
    output = tmp_path / "edges.json"
    output.write_text('{"edges": []}')
    use_fake(
        monkeypatch,
        "AGENT_PRACTICE_SPRAWL_GRIMP",
        output,
        FAKE_TOOL_ARGV=str(argv_file),
    )
    assert python_file_edges(root, make_cfg()) == []
    assert json.loads(argv_file.read_text(encoding="utf-8")) == [
        "--package",
        ".",
        "app",
    ]


def test_mixed_repo_finds_packages_outside_src(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = git_repo(
        {
            "src/main.ts": "export const a = 1;\n",
            "tool/__init__.py": "",
            "tool/a.py": "from tool import b\n",
            "tool/b.py": "",
        }
    )
    argv_file = tmp_path / "argv.json"
    output = tmp_path / "edges.json"
    output.write_text('{"edges": [["tool/a.py", "tool/b.py"]]}')
    use_fake(
        monkeypatch,
        "AGENT_PRACTICE_SPRAWL_GRIMP",
        output,
        FAKE_TOOL_ARGV=str(argv_file),
    )
    assert python_file_edges(root, make_cfg()) == [FileEdge("tool/a.py", "tool/b.py")]
    assert json.loads(argv_file.read_text(encoding="utf-8")) == [
        "--package",
        ".",
        "tool",
    ]


def test_packages_in_src_and_root_are_both_used(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    files = sample_files(PY_SAMPLE)
    files["tool/__init__.py"] = ""
    root = git_repo(files)
    argv_file = tmp_path / "argv.json"
    output = tmp_path / "edges.json"
    output.write_text('{"edges": []}')
    use_fake(
        monkeypatch,
        "AGENT_PRACTICE_SPRAWL_GRIMP",
        output,
        FAKE_TOOL_ARGV=str(argv_file),
    )
    assert python_file_edges(root, make_cfg()) == []
    assert json.loads(argv_file.read_text(encoding="utf-8")) == [
        "--package",
        ".",
        "tool",
        "--package",
        "src",
        "shop",
    ]


def test_no_python_packages_skips_the_tool(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = git_repo({"script.py": "print(1)\n"})
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_GRIMP", str(tmp_path / "no-such-grimp"))
    assert python_file_edges(root, make_cfg()) == []


def test_unpackaged_counts_only_files_outside_every_package(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"script.py": "x = 1\n", "tools/run.py": "y = 2\n"})
    assert python_packages(
        root, ["script.py", "tools/run.py", "a.ts"]
    ).unpackaged() == [
        "script.py",
        "tools/run.py",
    ]
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    files = ["pkg/__init__.py", "script.py"]
    assert python_packages(root, files).unpackaged() == ["script.py"]


def test_unpackaged_python_paths_lists_files_outside_every_package(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"script.py": "x = 1\n"})
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    files = ["pkg/__init__.py", "pkg/a.py", "script.py", "lib/z.py", "a.ts"]
    assert python_packages(root, files).unpackaged() == ["lib/z.py", "script.py"]
    assert python_packages(root, ["a.ts"]).unpackaged() == []


def test_generated_and_vendored_files_are_left_out() -> None:
    cfg = replace(make_cfg(), generated=("gen/**",), vendor=("third_party/**",))
    files = ["gen/x.py", "third_party/lib/y.py", "app/a.py", "app/b.ts"]
    assert graph_python_files(files, cfg) == ["app/a.py"]


def test_generated_and_vendored_files_never_reach_grimp(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = git_repo(
        {
            "app/__init__.py": "",
            "app/a.py": "",
            "third_party/vend/__init__.py": "",
            "third_party/vend/v.py": "",
        }
    )
    argv_file = tmp_path / "argv.json"
    output = tmp_path / "edges.json"
    output.write_text('{"edges": [["app/a.py", "third_party/vend/v.py"]]}')
    use_fake(
        monkeypatch,
        "AGENT_PRACTICE_SPRAWL_GRIMP",
        output,
        FAKE_TOOL_ARGV=str(argv_file),
    )
    cfg = replace(make_cfg(), vendor=("third_party/**",))
    assert python_file_edges(root, cfg) == []
    assert json.loads(argv_file.read_text(encoding="utf-8")) == [
        "--package",
        ".",
        "app",
    ]


def test_grimp_unavailable_returns_failed_result(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = git_repo(sample_files(PY_SAMPLE))
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_GRIMP", str(tmp_path / "no-such-grimp"))
    result = python_file_edges(root, make_cfg())
    assert isinstance(result, ToolResult)
    assert not result.ok
    assert "not found" in result.error


@pytest.mark.parametrize(
    "text",
    [
        "not json {",
        "[]",
        '{"edges": "nope"}',
        '{"edges": [["a.py"]]}',
        '{"edges": [[1, 2]]}',
        '{"edges": [null]}',
        "{}",
    ],
)
def test_garbage_grimp_output_is_unparseable_not_a_crash(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    text: str,
) -> None:
    root = git_repo(sample_files(PY_SAMPLE))
    output = tmp_path / "bad.json"
    output.write_text(text)
    use_fake(monkeypatch, "AGENT_PRACTICE_SPRAWL_GRIMP", output)
    result = python_file_edges(root, make_cfg())
    assert result == ToolResult(ok=False, stdout="", error="grimp: unparseable output")


def test_ts_fixture_keeps_local_drops_npm(
    git_repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = git_repo(sample_files(TS_SAMPLE))
    argv_file = root.parent / "argv.json"
    use_fake(
        monkeypatch,
        "AGENT_PRACTICE_SPRAWL_DEPCRUISE",
        FIXTURES / "depcruise.json",
        FAKE_TOOL_ARGV=str(argv_file),
    )
    assert ts_file_edges(root, make_cfg()) == [
        FileEdge("src/api.ts", "src/core.ts"),
        FileEdge("src/cli.ts", "src/api.ts"),
        FileEdge("src/cli.ts", "src/core.ts"),
    ]
    assert json.loads(argv_file.read_text(encoding="utf-8")) == [
        "--no-config",
        "--ts-config",
        "tsconfig.json",
        "--output-type",
        "json",
        "src",
    ]


def test_ts_nested_app_tsconfig_preferred_and_paths_repo_relative(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = git_repo(
        {
            "web/tsconfig.json": "{}",
            "web/tsconfig.app.json": "{}",
            "web/src/a.ts": "import './b';\n",
            "web/src/b.tsx": "",
        }
    )
    argv_file = tmp_path / "argv.json"
    output = tmp_path / "dc.json"
    output.write_text(
        json.dumps(
            {
                "modules": [
                    {
                        "source": "web/src/a.ts",
                        "dependencies": [
                            {
                                "resolved": "web/src/b.tsx",
                                "dependencyTypes": ["local", "import"],
                            },
                            {
                                "resolved": "web/node_modules/x/index.ts",
                                "dependencyTypes": ["local"],
                            },
                        ],
                    }
                ]
            }
        )
    )
    use_fake(
        monkeypatch,
        "AGENT_PRACTICE_SPRAWL_DEPCRUISE",
        output,
        FAKE_TOOL_ARGV=str(argv_file),
    )
    assert ts_file_edges(root, make_cfg()) == [
        FileEdge("web/src/a.ts", "web/src/b.tsx")
    ]
    assert json.loads(argv_file.read_text(encoding="utf-8"))[2] == (
        "web/tsconfig.app.json"
    )
    assert json.loads(argv_file.read_text(encoding="utf-8"))[-1] == "web/src"


def test_zero_modules_with_ts_files_is_tool_failure(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = git_repo(sample_files(TS_SAMPLE))
    output = tmp_path / "dc.json"
    output.write_text('{"modules": [], "summary": {}}')
    use_fake(monkeypatch, "AGENT_PRACTICE_SPRAWL_DEPCRUISE", output)
    result = ts_file_edges(root, make_cfg())
    assert isinstance(result, ToolResult)
    assert not result.ok
    assert "TypeScript compiler not found" in result.error


def test_no_ts_files_skips_the_tool(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = git_repo({"tsconfig.json": "{}", "a.py": ""})
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_DEPCRUISE", str(tmp_path / "no-such-tool")
    )
    assert ts_file_edges(root, make_cfg()) == []


@pytest.mark.parametrize(
    "text",
    ["not json", "[]", '{"modules": 3}', '{"modules": [{"source": 1}]}'],
)
def test_garbage_depcruise_output_is_unparseable_not_a_crash(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    text: str,
) -> None:
    root = git_repo(sample_files(TS_SAMPLE))
    output = tmp_path / "bad.json"
    output.write_text(text)
    use_fake(monkeypatch, "AGENT_PRACTICE_SPRAWL_DEPCRUISE", output)
    result = ts_file_edges(root, make_cfg())
    assert result == ToolResult(
        ok=False, stdout="", error="dependency-cruiser: unparseable output"
    )


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not on PATH")
def test_real_grimp_on_sample_repo(
    git_repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_GRIMP", raising=False)
    root = git_repo(sample_files(PY_SAMPLE))
    assert python_file_edges(root, make_cfg()) == fixture_edges()
    assert not (root / ".grimp_cache").exists()


ALPHA = "marketplace/plugins/alpha"
BETA = "marketplace/plugins/beta"
GAMMA = "marketplace/plugins/gamma"
PLUGIN_TESTS = ("**/tests/**",)
PLUGINS_REPO = {
    f"{ALPHA}/scripts/alpha_pkg/__init__.py": "",
    f"{ALPHA}/scripts/alpha_pkg/a.py": (
        "from alpha_pkg import b\nfrom beta_pkg import c\n"
    ),
    f"{ALPHA}/scripts/alpha_pkg/b.py": "VALUE = 1\n",
    f"{ALPHA}/scripts/run_alpha.py": "from alpha_pkg import a\n",
    f"{ALPHA}/tests/__init__.py": "",
    f"{ALPHA}/tests/test_a.py": "from alpha_pkg import a\n",
    f"{BETA}/scripts/beta_pkg/__init__.py": "",
    f"{BETA}/scripts/beta_pkg/c.py": "VALUE = 2\n",
    f"{BETA}/tests/__init__.py": "",
    f"{BETA}/tests/test_c.py": "from beta_pkg import c\n",
}
GAMMA_LIB = {
    f"{GAMMA}/lib/__init__.py": "",
    f"{GAMMA}/lib/inner/__init__.py": "",
    f"{GAMMA}/lib/inner/m.py": "from inner import n\n",
    f"{GAMMA}/lib/inner/n.py": "VALUE = 3\n",
}
PLUGIN_EDGES = [
    FileEdge(f"{ALPHA}/scripts/alpha_pkg/a.py", f"{ALPHA}/scripts/alpha_pkg/b.py"),
    FileEdge(f"{ALPHA}/scripts/alpha_pkg/a.py", f"{BETA}/scripts/beta_pkg/c.py"),
]
GAMMA_EDGE = FileEdge(f"{GAMMA}/lib/inner/m.py", f"{GAMMA}/lib/inner/n.py")


def test_packages_under_plugin_scripts_folders_are_found(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = git_repo(PLUGINS_REPO)
    argv_file = tmp_path / "argv.json"
    output = tmp_path / "edges.json"
    output.write_text(
        json.dumps({"edges": [[e.importer, e.imported] for e in PLUGIN_EDGES]})
    )
    use_fake(
        monkeypatch,
        "AGENT_PRACTICE_SPRAWL_GRIMP",
        output,
        FAKE_TOOL_ARGV=str(argv_file),
    )
    cfg = make_cfg(tests=PLUGIN_TESTS)
    assert python_file_edges(root, cfg) == PLUGIN_EDGES
    assert json.loads(argv_file.read_text(encoding="utf-8")) == [
        "--package",
        f"{ALPHA}/scripts",
        "alpha_pkg",
        "--package",
        f"{BETA}/scripts",
        "beta_pkg",
    ]
    files = [path for path in PLUGINS_REPO if "/tests/" not in path]
    assert python_packages(root, files).unpackaged() == [
        f"{ALPHA}/scripts/run_alpha.py"
    ]


def test_test_packages_under_several_roots_are_skipped_with_a_note(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo(PLUGINS_REPO)
    found = python_packages(root, PLUGINS_REPO)
    assert found.packages == (
        Package(f"{ALPHA}/scripts", "alpha_pkg"),
        Package(f"{BETA}/scripts", "beta_pkg"),
    )
    assert found.notes == (
        f"Python package tests is under several import roots ({ALPHA}, {BETA}); "
        "its imports are not read",
    )
    assert found.unpackaged() == [
        f"{ALPHA}/scripts/run_alpha.py",
        f"{ALPHA}/tests/__init__.py",
        f"{ALPHA}/tests/test_a.py",
        f"{BETA}/tests/__init__.py",
        f"{BETA}/tests/test_c.py",
    ]


def test_folder_without_init_inside_a_package_is_not_held(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {"pkg/__init__.py": "", "pkg/a.py": "", "pkg/loose/b.py": ""}
    root = git_repo(files)
    found = python_packages(root, files)
    assert found.packages == (Package(".", "pkg"),)
    assert found.unpackaged() == ["pkg/loose/b.py"]


def test_python_roots_add_an_import_root_detection_misses(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = git_repo(GAMMA_LIB)
    assert python_packages(root, GAMMA_LIB).packages == (Package(GAMMA, "lib"),)
    argv_file = tmp_path / "argv.json"
    output = tmp_path / "edges.json"
    output.write_text('{"edges": []}')
    use_fake(
        monkeypatch,
        "AGENT_PRACTICE_SPRAWL_GRIMP",
        output,
        FAKE_TOOL_ARGV=str(argv_file),
    )
    cfg = make_cfg(python_roots=(f"{GAMMA}/lib",))
    assert python_file_edges(root, cfg) == []
    assert json.loads(argv_file.read_text(encoding="utf-8")) == [
        "--package",
        GAMMA,
        "lib",
        "--package",
        f"{GAMMA}/lib",
        "inner",
    ]


def test_python_root_package_named_like_a_detected_one_clashes(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {**GAMMA_LIB, "inner/__init__.py": "", "inner/x.py": ""}
    root = git_repo(files)
    found = python_packages(root, files, [f"{GAMMA}/lib"])
    assert found.packages == (Package(GAMMA, "lib"),)
    assert len(found.notes) == 1
    assert found.notes[0].startswith("Python package inner is under")
    assert found.unpackaged() == ["inner/__init__.py", "inner/x.py"]


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not on PATH")
def test_real_grimp_reads_edges_across_plugin_roots(
    git_repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_GRIMP", raising=False)
    root = git_repo({**PLUGINS_REPO, **GAMMA_LIB})
    assert python_file_edges(root, make_cfg(tests=PLUGIN_TESTS)) == PLUGIN_EDGES
    with_root = make_cfg(tests=PLUGIN_TESTS, python_roots=(f"{GAMMA}/lib",))
    assert python_file_edges(root, with_root) == sorted([*PLUGIN_EDGES, GAMMA_EDGE])


STDLIB_NAMED = {
    "types/__init__.py": "",
    "types/t.py": "from app import a\n",
    "gc/__init__.py": "",
    "json/__init__.py": "",
    "json/j.py": "from app import a\n",
    "app/__init__.py": "",
    "app/a.py": "from app import b\n",
    "app/b.py": "",
}


def test_packages_named_like_stdlib_modules_are_skipped_with_a_note(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo(STDLIB_NAMED)
    found = python_packages(root, STDLIB_NAMED)
    assert found.packages == (Package(".", "app"),)
    assert found.notes == tuple(
        f"Python package {name} (.) has the name of a standard library module; "
        "its imports are not read"
        for name in ("gc", "json", "types")
    )
    assert found.unpackaged() == sorted(
        path for path in STDLIB_NAMED if not path.startswith("app/")
    )


def test_python_root_without_a_package_gets_a_note(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {"app/__init__.py": "", "app/a.py": "", "loose/x.py": ""}
    root = git_repo(files)
    found = python_packages(root, files, ["loose", "app"])
    assert found.notes == (
        "[graph] python_roots entry loose holds no Python package",
        "[graph] python_roots entry app holds no Python package",
    )


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not on PATH")
def test_real_grimp_dump_skips_names_imported_from_elsewhere(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo(STDLIB_NAMED)
    args = ["--package", ".", "types", "--package", ".", "gc"]
    args += ["--package", ".", "json", "--package", ".", "app"]
    done = subprocess.run(
        [*GRIMP_DEFAULT, *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        timeout=GRAPH_TIMEOUT,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"edges": [["app/a.py", "app/b.py"]]}
    for name in ("types", "gc", "json"):
        assert f"skipped {name}: imports from outside ." in done.stderr


def test_ts_default_path_scans_src_alone(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = git_repo(
        {"tsconfig.json": "{}", "src/a.ts": "", "other/b.ts": "", "top.ts": ""}
    )
    argv_file = tmp_path / "argv.json"
    use_fake(
        monkeypatch,
        "AGENT_PRACTICE_SPRAWL_DEPCRUISE",
        FIXTURES / "depcruise.json",
        FAKE_TOOL_ARGV=str(argv_file),
    )
    ts_file_edges(root, make_cfg())
    assert json.loads(argv_file.read_text(encoding="utf-8"))[5:] == ["src"]


OVERDEEP = {
    "src/pkg/__init__.py": "",
    "src/pkg/a.py": "from pkg import b\n",
    "src/pkg/b.py": "VALUE = 1\n",
    "src/pkg/gap/inner/__init__.py": "",
    "src/pkg/gap/inner/sub/__init__.py": "",
    "src/pkg/gap/inner/sub/m.py": "from .... import x\n",
}
OVERDEEP_NOTE = (
    "Python package inner has a relative import above its top in "
    "src/pkg/gap/inner/sub/m.py; its imports are not read"
)


def test_package_with_relative_import_above_its_top_is_skipped(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo(OVERDEEP)
    found = python_packages(root, OVERDEEP)
    assert found.packages == (Package("src", "pkg"),)
    assert found.notes == (OVERDEEP_NOTE,)


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not on PATH")
def test_real_grimp_survives_relative_import_above_a_package(
    git_repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_GRIMP", raising=False)
    root = git_repo(OVERDEEP)
    assert python_file_edges(root, make_cfg()) == [
        FileEdge("src/pkg/a.py", "src/pkg/b.py")
    ]
