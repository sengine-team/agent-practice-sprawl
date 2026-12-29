"""Tests for package candidates inside one repo."""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from agent_practice_sprawl.config import Config, Module
from agent_practice_sprawl.config.model import Hygiene
from agent_practice_sprawl.portfolio.deps.edges import all_edges
from agent_practice_sprawl.portfolio.deps.packages import (
    has_own_tests,
    instability,
    is_pure,
    module_graph,
    package_candidates,
    stable_enough,
)
from agent_practice_sprawl.readers.graph import FileEdge
from agent_practice_sprawl.readers.tool_result import ToolResult

if TYPE_CHECKING:
    import pytest

FIXTURES = Path(__file__).parents[1] / "fixtures"
FAKE_TOOL = f"{sys.executable} {FIXTURES / 'fake_tool.py'}"
APP = "src/app"


def cfg() -> Config:
    modules = tuple(
        Module(name=name, paths=(f"{APP}/{name}.py",), budget_lines=0, reason="t")
        for name in ("util", "alpha", "beta")
    )
    return Config(
        mode="observe",
        source=("src/**",),
        tests=("tests/**",),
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


def edge(importer: str, imported: str) -> FileEdge:
    return FileEdge(importer, imported)


def scratch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pairs: list[list[str]]
) -> Path:
    """Write a plain folder (no git) of app and test files and fake grimp's edges."""
    root = tmp_path / "farm"
    names = {p for pair in pairs for p in pair}
    names |= {f"{APP}/__init__.py", f"{APP}/util.py", f"{APP}/alpha.py"}
    names |= {f"{APP}/beta.py"}
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("x = 1\n", encoding="utf-8")
    output = tmp_path / "edges.json"
    output.write_text(json.dumps({"edges": pairs}), encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_GRIMP", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(output))
    return root


BASE = [
    [f"{APP}/alpha.py", f"{APP}/util.py"],
    [f"{APP}/beta.py", f"{APP}/util.py"],
    ["tests/test_util.py", f"{APP}/util.py"],
]


def test_pure_stable_two_consumers_with_tests_is_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = scratch(tmp_path, monkeypatch, BASE)
    found = package_candidates(root, cfg())
    assert not isinstance(found, ToolResult)
    assert [c.module for c in found] == ["util"]
    only = found[0]
    assert only.consumers == (("alpha", 1.0), ("beta", 1.0))
    assert only.instability == 0.0
    assert only.tests == ("tests/test_util.py",)


def test_imports_app_module_not_pure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pairs = [*BASE, [f"{APP}/util.py", f"{APP}/alpha.py"]]
    root = scratch(tmp_path, monkeypatch, pairs)
    graph = module_graph([edge(a, b) for a, b in pairs], cfg())
    assert not is_pure(graph, "util")
    assert package_candidates(root, cfg()) == []


def test_less_stable_than_consumer_rejected() -> None:
    # m: Ce=1, Ca=9 -> 0.1. calm: Ce=1, Ca=19 -> 0.05, so m is less stable.
    graph: dict[str, set[str]] = {"m": {"x"}, "x": set(), "calm": {"m"}}
    graph |= {f"a{n}": {"m"} for n in range(8)}
    graph |= {f"b{n}": {"calm"} for n in range(19)}
    assert instability(graph, "m") == 0.1
    assert instability(graph, "calm") == 0.05
    assert not stable_enough(graph, "m", {"calm"})
    assert stable_enough(graph, "m", {"a0"})


def test_equal_instability_to_consumer_rejected() -> None:
    graph = {"m": set[str](), "c": set[str]()}
    assert instability(graph, "m") == 0.0
    assert not stable_enough(graph, "m", {"c"})


def test_instability_threshold() -> None:
    graph = {"m": {"x", "y"}, "x": set[str](), "y": set[str](), "c": {"m"}}
    graph |= {f"c{n}": {"m"} for n in range(9)}
    assert round(instability(graph, "m"), 3) == 0.167
    assert stable_enough(graph, "m", {"c"})


def test_one_consumer_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pairs = [BASE[0], BASE[2]]
    root = scratch(tmp_path, monkeypatch, pairs)
    assert package_candidates(root, cfg()) == []


def test_test_importing_another_module_is_not_own_tests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pairs = [*BASE[:2], ["tests/test_util.py", f"{APP}/util.py"]]
    pairs.append(["tests/test_util.py", f"{APP}/alpha.py"])
    root = scratch(tmp_path, monkeypatch, pairs)
    assert not has_own_tests(root, cfg(), "util")
    assert package_candidates(root, cfg()) == []


def test_has_own_tests_true(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = scratch(tmp_path, monkeypatch, BASE)
    assert has_own_tests(root, cfg(), "util")
    assert not has_own_tests(root, cfg(), "alpha")


def test_grimp_failure_is_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = scratch(tmp_path, monkeypatch, BASE)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_GRIMP", str(tmp_path / "no-such-grimp"))
    assert isinstance(package_candidates(root, cfg()), ToolResult)


def write_tree(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def fake_grimp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pairs: list[list[str]]
) -> None:
    output = tmp_path / "grimp.json"
    output.write_text(json.dumps({"edges": pairs}), encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_GRIMP", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(output))


def app_tree(root: Path, test_text: str) -> None:
    """A farm-style folder: a package under src and a bare tests folder."""
    write_tree(
        root,
        {
            f"{APP}/__init__.py": "",
            f"{APP}/util.py": "def f() -> int:\n    return 1\n",
            f"{APP}/alpha.py": "from app import util\n",
            f"{APP}/beta.py": "from app import util\n",
            "tests/test_util.py": test_text,
        },
    )


SOURCE_PAIRS = [
    [f"{APP}/alpha.py", f"{APP}/util.py"],
    [f"{APP}/beta.py", f"{APP}/util.py"],
]


def test_bare_tests_folder_gets_edges_from_ast(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "farm"
    app_tree(root, "import app.util\n")
    fake_grimp(tmp_path, monkeypatch, SOURCE_PAIRS)
    assert has_own_tests(root, cfg(), "util") is True


def test_test_importing_unassigned_init_still_own_tests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "farm"
    app_tree(root, "from app import util\nfrom app.util import f\n")
    fake_grimp(tmp_path, monkeypatch, SOURCE_PAIRS)
    edges = all_edges(root, cfg())
    assert not isinstance(edges, ToolResult)
    assert FileEdge("tests/test_util.py", f"{APP}/__init__.py") in edges
    assert has_own_tests(root, cfg(), "util") is True


def test_ast_test_importing_two_modules_not_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "farm"
    app_tree(root, "import app.util\nimport app.alpha\n")
    fake_grimp(tmp_path, monkeypatch, SOURCE_PAIRS)
    assert has_own_tests(root, cfg(), "util") is False


def test_end_to_end_candidate_on_plain_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "farm"
    app_tree(root, "import app.util\n")
    fake_grimp(tmp_path, monkeypatch, SOURCE_PAIRS)
    found = package_candidates(root, cfg())
    assert not isinstance(found, ToolResult)
    assert [(c.module, c.tests) for c in found] == [("util", ("tests/test_util.py",))]


def ts_cfg() -> Config:
    modules = tuple(
        Module(name=name, paths=(f"src/{name}.ts",), budget_lines=0, reason="t")
        for name in ("util", "alpha", "beta")
    )
    return replace(cfg(), modules=modules)


def test_typescript_candidate_with_tests_beside_src(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "farm"
    write_tree(
        root,
        {
            "tsconfig.json": "{}",
            "src/util.ts": "export const f = 1;\n",
            "src/alpha.ts": "import './util';\n",
            "src/beta.ts": "import './util';\n",
            "tests/util.test.ts": "import '../src/util';\n",
        },
    )
    pairs = [
        ("src/alpha.ts", "src/util.ts"),
        ("src/beta.ts", "src/util.ts"),
        ("tests/util.test.ts", "src/util.ts"),
    ]
    modules = [
        {
            "source": a,
            "dependencies": [{"resolved": b, "dependencyTypes": ["local"]}],
        }
        for a, b in pairs
    ]
    output = tmp_path / "dc.json"
    output.write_text(json.dumps({"modules": modules}), encoding="utf-8")
    argv = tmp_path / "argv.json"
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_DEPCRUISE", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(output))
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    assert has_own_tests(root, ts_cfg(), "util") is True
    assert json.loads(argv.read_text(encoding="utf-8"))[-2:] == ["src", "tests"]
    found = package_candidates(root, ts_cfg())
    assert not isinstance(found, ToolResult)
    assert [c.module for c in found] == ["util"]
