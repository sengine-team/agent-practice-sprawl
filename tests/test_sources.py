from __future__ import annotations

import sys
import threading
import time
from dataclasses import replace
from typing import TYPE_CHECKING

from agent_practice_sprawl.checks import (
    code_sources,
    design_sources,
    runner,
)
from agent_practice_sprawl.checks.details import section_severity
from agent_practice_sprawl.checks.measurement import measure, measurement_to_json
from agent_practice_sprawl.checks.model import (
    ALL_IDS_PREFIX,
    UNPACKAGED_PYTHON,
    SharedInputs,
    Source,
)
from agent_practice_sprawl.checks.registry import REGISTRY
from agent_practice_sprawl.checks.repo_checks import run_boundaries
from agent_practice_sprawl.checks.runner import run_sources
from agent_practice_sprawl.config import Config, Module, Severity
from agent_practice_sprawl.config.model import Boundary, Hygiene
from agent_practice_sprawl.readers.functions import FunctionMetric
from agent_practice_sprawl.readers.graph import EDGE_IMPORTERS, GRAPH_NOTES, FileEdge
from agent_practice_sprawl.readers.package_coverage import PythonPackages
from agent_practice_sprawl.readers.packages import Package
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.readers.tools import run_tool, tool_deadline
from agent_practice_sprawl.records import SourceResult
from conftest import FAKE_TOOL

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    import pytest
    from agent_practice_sprawl.baseline import Counts
    from agent_practice_sprawl.scope.measurement import ScopeInputs


def make_cfg(
    *,
    modules: tuple[Module, ...] = (),
    section_severity: dict[str, Severity] | None = None,
) -> Config:
    return Config(
        mode="observe",
        source=("**",),
        tests=("tests/**",),
        modules=modules,
        cyclomatic_limit=15,
        warn_lines=800,
        dup_min_lines=12,
        rejected=(),
        boundaries=(),
        hygiene=Hygiene((), False, None),
        section_severity=section_severity or {},
    )


def empty_shared() -> SharedInputs:
    return SharedInputs(files=[], test_files=[])


def fixed(section: str, counts: dict[str, int]) -> Callable[..., SourceResult]:
    def run(_root: Path, _cfg: Config, _shared: SharedInputs) -> SourceResult:
        return SourceResult(counts={section: counts}, extra={})

    return run


def test_registry_has_plan_one_scope_and_smell_sources() -> None:
    assert [(s.name, s.cost) for s in REGISTRY] == [
        ("lizard", "fast"),
        ("jscpd", "fast"),
        ("graph", "fast"),
        ("repo-checks", "fast"),
        ("exceptions", "fast"),
        ("astgrep", "fast"),
        ("scope", "fast"),
        ("history", "full"),
        ("cochange", "full"),
        ("arch-history", "full"),
        ("architecture", "fast"),
        ("structure", "fast"),
        ("literals", "fast"),
        ("module-cycles", "fast"),
        ("module-fan", "fast"),
        ("module-cohesion", "fast"),
        ("module-shallow", "fast"),
        ("module-weight", "fast"),
        ("folder-sprawl", "fast"),
        ("smells-python", "fast"),
        ("smells-astgrep", "fast"),
        ("smells-functions", "fast"),
        ("smells-ts", "full"),
        ("private-access", "fast"),
        ("schema-coexistence", "fast"),
        ("deprecations", "fast"),
        ("toctou", "fast"),
        ("writes", "fast"),
        ("api-break", "full"),
        ("dead-code", "full"),
        ("contract-drift", "full"),
        ("reuse", "fast"),
        ("reuse-low-use", "full"),
        ("licenses-python", "full"),
        ("licenses-rust", "full"),
        ("licenses-npm", "full"),
        ("charters", "fast"),
        ("boundaries", "fast"),
        ("boundaries-rust", "full"),
        ("boundaries-native", "full"),
        ("adr-trace", "fast"),
    ]
    assert {s.name: s.sections for s in REGISTRY} == {
        "lizard": ("functions",),
        "jscpd": ("clones",),
        "graph": ("edges",),
        "repo-checks": (),
        "exceptions": ("exceptions",),
        "licenses-python": (),
        "licenses-rust": (),
        "licenses-npm": (),
        "astgrep": (),
        "scope": (
            "module-cluster",
            "module-capability",
            "module-consumer",
            "module-surface",
            "module-prefixes",
        ),
        "history": (),
        "cochange": ("module-cochange",),
        "arch-history": (
            "arch-unstable-interface",
            "arch-crossing",
            "arch-divergent",
        ),
        "smells-python": (),
        "smells-astgrep": (),
        "smells-functions": (),
        "smells-ts": (),
        "architecture": ("arch-version-pair", "arch-dead-shim", "arch-shim"),
        "structure": ("arch-single-impl", "arch-passthrough", "arch-middle-man"),
        "literals": ("arch-repeated-literal",),
        "private-access": ("private-access",),
        "schema-coexistence": ("schema-coexistence",),
        "module-cycles": ("module-cycles",),
        "module-fan": ("module-fan-in", "module-fan-out"),
        "module-cohesion": ("module-cohesion",),
        "module-shallow": ("module-shallow",),
        "module-weight": ("module-weight",),
        "folder-sprawl": ("folder-sprawl",),
        "deprecations": ("deprecated-callers", "shim-without-deprecation"),
        "toctou": ("toctou",),
        "writes": ("write-capability", "write-ownership"),
        "api-break": ("arch-api-break",),
        "reuse": ("reimplementation", "fork-or-upstream"),
        "reuse-low-use": ("vendor-or-clean-room",),
        "dead-code": ("arch-dead-code", "arch-unused-dependency"),
        "charters": (),
        "boundaries": ("boundary-edges",),
        "boundaries-rust": ("boundary-edges-full",),
        "boundaries-native": (),
        "contract-drift": ("contract-drift",),
        "adr-trace": ("adr-trace",),
    }
    assert section_severity("boundary-edges", make_cfg()) == "warn"


def test_section_severity_defaults_and_override() -> None:
    cfg = make_cfg(section_severity={"clones": "warn", "smells": "fail"})
    assert section_severity("functions", cfg) == "fail"
    assert section_severity("edges", cfg) == "fail"
    assert section_severity("clones", cfg) == "warn"
    assert section_severity("smells", cfg) == "fail"
    assert section_severity("anything-new", cfg) == "warn"


def test_slow_source_times_out_alone(tmp_path: Path) -> None:
    release = threading.Event()

    def slow(_root: Path, _cfg: Config, _shared: SharedInputs) -> SourceResult:
        release.wait(10)
        return SourceResult(counts={"slow": {"a.py::f": 1}}, extra={})

    registry = [
        Source("slow", "fast", slow, ("slow",)),
        Source("quick", "fast", fixed("quick", {"b.py::g": 2}), ("quick",)),
    ]
    started = time.monotonic()
    try:
        counts, _extra, unavailable, _runtimes, _skipped = run_sources(
            tmp_path,
            make_cfg(),
            False,
            0.15,
            shared=empty_shared(),
            registry=registry,
        )
        elapsed = time.monotonic() - started
    finally:
        release.set()
    assert elapsed < 1.0
    assert unavailable == {"slow": "timeout"}
    assert counts == {"quick": {"b.py::g": 2}}


def test_graph_timeout_extends_only_graph_and_its_readers(tmp_path: Path) -> None:
    release = threading.Event()

    def gated(section: str, wait_s: float) -> Source:
        def run(_root: Path, _cfg: Config, _shared: SharedInputs) -> SourceResult:
            if wait_s > 0:
                release.wait(wait_s)
            return SourceResult(counts={section: {"item": 1}}, extra={})

        return Source(section, "fast", run, (section,))

    registry = [
        gated("unrelated", 5.0),
        replace(gated("reader", 0), requires=("graph",)),
        gated("graph", 0.16),
    ]
    cfg = replace(make_cfg(), graph_timeout_seconds=17)
    try:
        result = run_sources(
            tmp_path, cfg, False, 0.12, registry=registry, shared=empty_shared()
        )
    finally:
        release.set()
    assert result.counts == {"graph": {"item": 1}, "reader": {"item": 1}}
    assert result.unavailable == {"unrelated": "timeout"}


def test_reuse_timeout_extends_only_reuse(tmp_path: Path) -> None:
    release = threading.Event()

    def gated(section: str, wait_s: float) -> Source:
        def run(_root: Path, _cfg: Config, _shared: SharedInputs) -> SourceResult:
            release.wait(wait_s)
            return SourceResult(counts={section: {"item": 1}}, extra={})

        return Source(section, "fast", run, (section,))

    base = make_cfg()
    cfg = replace(base, reuse=replace(base.reuse, timeout_seconds=5))
    try:
        result = run_sources(
            tmp_path,
            cfg,
            False,
            0.12,
            registry=[gated("unrelated", 5.0), gated("reuse", 0.16)],
            shared=empty_shared(),
        )
    finally:
        release.set()
    assert result.counts == {"reuse": {"item": 1}}
    assert result.unavailable == {"unrelated": "timeout"}

    release_plain = threading.Event()

    def blocked(section: str) -> Source:
        def run(_root: Path, _cfg: Config, _shared: SharedInputs) -> SourceResult:
            release_plain.wait(5.0)
            return SourceResult(counts={section: {"item": 1}}, extra={})

        return Source(section, "fast", run, (section,))

    try:
        plain = run_sources(
            tmp_path,
            base,
            False,
            0.1,
            registry=[blocked("unrelated"), blocked("reuse")],
            shared=empty_shared(),
        )
    finally:
        release_plain.set()
    assert plain.unavailable == {"unrelated": "timeout", "reuse": "timeout"}


def test_full_sources_skipped_unless_full(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"a.py": "x = 1\n"})
    registry = [
        Source("cheap", "fast", fixed("cheap", {"a.py::f": 1}), ("cheap",)),
        Source("costly", "full", fixed("costly", {"a.py::g": 3}), ("costly",)),
    ]
    fast = measure(root, make_cfg(), registry=registry)
    assert fast.counts == {"cheap": {"a.py::f": 1}}
    assert fast.sections_by_source == {"cheap": ["cheap"]}
    full = measure(root, make_cfg(), full=True, registry=registry)
    assert full.counts == {"cheap": {"a.py::f": 1}, "costly": {"a.py::g": 3}}
    assert full.sections_by_source == {"cheap": ["cheap"], "costly": ["costly"]}


def test_source_exception_is_unavailable_not_crash(tmp_path: Path) -> None:
    def broken(_root: Path, _cfg: Config, _shared: SharedInputs) -> SourceResult:
        raise RuntimeError("boom")

    registry = [
        Source("broken", "fast", broken, ("broken",)),
        Source("fine", "fast", fixed("fine", {}), ("fine",)),
    ]
    counts, _extra, unavailable, _runtimes, _skipped = run_sources(
        tmp_path, make_cfg(), False, 5, shared=empty_shared(), registry=registry
    )
    assert unavailable == {"broken": "error: RuntimeError: boom"}
    assert counts == {"fine": {}}


def test_tool_failure_is_unavailable_with_its_error(tmp_path: Path) -> None:
    def failing(_root: Path, _cfg: Config, _shared: SharedInputs) -> ToolResult:
        return ToolResult(ok=False, stdout="", error="uvx: not found")

    registry = [Source("failing", "fast", failing, ("failing",))]
    counts, _extra, unavailable, _runtimes, _skipped = run_sources(
        tmp_path, make_cfg(), False, 5, shared=empty_shared(), registry=registry
    )
    assert unavailable == {"failing": "uvx: not found"}
    assert counts == {}


def test_lizard_source_keeps_only_functions_over_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    metrics = [
        FunctionMetric("a.py", "f", 16, 10, 1, 10),
        FunctionMetric("a.py", "f", 20, 10, 20, 40),
        FunctionMetric("a.py", "g", 15, 10, 50, 60),
    ]
    monkeypatch.setattr(code_sources, "run_lizard", lambda _root, _paths: metrics)
    shared = empty_shared()
    result = code_sources.lizard_source(tmp_path, make_cfg(), shared)
    assert isinstance(result, SourceResult)
    assert result.counts == {"functions": {"a.py::f": 16, "a.py::f#2": 20}}
    assert shared.functions == metrics


def test_graph_source_fails_whole_when_one_tool_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edge = FileEdge("a/x.ts", "b/y.ts")
    monkeypatch.setattr(
        code_sources,
        "python_file_edges",
        lambda *_a, **_k: ToolResult(ok=False, stdout="", error="uv: exit 1"),
    )
    monkeypatch.setattr(code_sources, "ts_file_edges", lambda _root, _cfg: [edge])
    shared = empty_shared()
    result = code_sources.graph_source(tmp_path, make_cfg(), shared)
    assert result == ToolResult(ok=False, stdout="", error="uv: exit 1")
    assert shared.edges == []


def test_graph_source_gives_module_edges_with_value_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    py_edge = FileEdge("a/x.py", "b/y.py")
    ts_edge = FileEdge("a/x.ts", "a/z.ts")
    monkeypatch.setattr(code_sources, "python_file_edges", lambda *_a, **_k: [py_edge])
    monkeypatch.setattr(code_sources, "ts_file_edges", lambda _root, _cfg: [ts_edge])
    modules = (Module("a", ("a/**",), 100, "r"), Module("b", ("b/**",), 100, "r"))
    shared = empty_shared()
    result = code_sources.graph_source(tmp_path, make_cfg(modules=modules), shared)
    assert isinstance(result, SourceResult)
    assert result.counts == {"edges": {"a -> b : b/y.py": 1}}
    assert result.extra == {EDGE_IMPORTERS: {"a -> b : b/y.py": ["a/x.py"]}}
    assert shared.edges == [py_edge, ts_edge]


def test_graph_source_counts_python_files_outside_packages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(code_sources, "python_file_edges", lambda *_a, **_k: [])
    monkeypatch.setattr(code_sources, "ts_file_edges", lambda *_a, **_k: [])
    shared = SharedInputs(files=["a.py", "tools/b.py", "c.ts"], test_files=[])
    result = code_sources.graph_source(tmp_path, make_cfg(), shared)
    assert isinstance(result, SourceResult)
    assert result.extra == {UNPACKAGED_PYTHON: 2}


def test_graph_source_shares_the_unpackaged_python_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(code_sources, "python_file_edges", lambda *_a, **_k: [])
    monkeypatch.setattr(code_sources, "ts_file_edges", lambda *_a, **_k: [])
    shared = SharedInputs(files=["a.py", "tools/b.py", "c.ts"], test_files=[])
    code_sources.graph_source(tmp_path, make_cfg(), shared)
    assert shared.unpackaged == ["a.py", "tools/b.py"]


def test_graph_source_counts_only_files_outside_packages_and_notes_clashes(
    git_repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    files = {
        "a/scripts/pkg/__init__.py": "",
        "a/scripts/pkg/x.py": "",
        "a/scripts/same/__init__.py": "",
        "b/scripts/same/__init__.py": "",
        "a/run.py": "",
    }
    root = git_repo(files)
    monkeypatch.setattr(code_sources, "python_file_edges", lambda *_a, **_k: [])
    monkeypatch.setattr(code_sources, "ts_file_edges", lambda *_a, **_k: [])
    shared = SharedInputs(files=sorted(files), test_files=[])
    result = code_sources.graph_source(root, make_cfg(), shared)
    assert isinstance(result, SourceResult)
    assert shared.unpackaged == [
        "a/run.py",
        "a/scripts/same/__init__.py",
        "b/scripts/same/__init__.py",
    ]
    assert result.extra == {
        UNPACKAGED_PYTHON: 3,
        GRAPH_NOTES: [
            "Python package same is under several import roots "
            "(a/scripts, b/scripts); its imports are not read"
        ],
    }


def test_graph_source_leaves_out_loose_and_vendored_files(
    git_repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    files = {
        "pkg/__init__.py": "",
        "hooks/run.py": "",
        "third_party/v/__init__.py": "",
        "third_party/v/x.py": "",
        "gen/out.py": "",
        "tools/loose.py": "",
    }
    root = git_repo(files)
    seen: list[object] = []

    def spy(*_a: object, **kwargs: object) -> list[FileEdge]:
        seen.append(kwargs["found"])
        return []

    monkeypatch.setattr(code_sources, "python_file_edges", spy)
    monkeypatch.setattr(code_sources, "ts_file_edges", lambda *_a, **_k: [])
    cfg = replace(
        make_cfg(),
        vendor=("third_party/**",),
        generated=("gen/**",),
        loose_python=("hooks/**",),
    )
    shared = SharedInputs(files=sorted(files), test_files=[])
    result = code_sources.graph_source(root, cfg, shared)
    assert isinstance(result, SourceResult)
    assert shared.unpackaged == ["hooks/run.py", "tools/loose.py"]
    assert result.extra == {UNPACKAGED_PYTHON: 1}
    (found,) = seen
    assert isinstance(found, PythonPackages)
    assert found.packages == (Package(".", "pkg"),)


def test_scope_source_passes_the_unpackaged_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[Sequence[str]] = []

    def spy(_cfg: Config, inputs: ScopeInputs) -> tuple[Counts, dict[str, object]]:
        seen.append(inputs.unpackaged)
        return {}, {}

    monkeypatch.setattr(design_sources, "scope_counts", spy)
    shared = SharedInputs(files=["a.py"], test_files=[], unpackaged=["a.py"])
    design_sources.scope_source(tmp_path, make_cfg(), shared)
    assert seen == [["a.py"]]


def test_measure_counts_lines_and_large_files(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo(
        {"a/x.py": "1\n2\n\n3\n", "big.py": "x\n" * 801, "tests/t.py": "t\n"}
    )
    cfg = make_cfg(modules=(Module("a", ("a/**",), 10, "r"),))
    seen: list[SharedInputs] = []

    def spy(_root: Path, _cfg: Config, shared: SharedInputs) -> SourceResult:
        seen.append(shared)
        return SourceResult(counts={}, extra={"note": "hi"})

    m = measure(root, cfg, registry=[Source("spy", "fast", spy)])
    assert m.module_lines == {"a": 3, "unassigned": 801}
    assert m.large_files == {"big.py": 801}
    assert m.extra == {"note": "hi"}
    assert seen[0].files == ["a/x.py", "big.py"]
    assert seen[0].test_files == ["tests/t.py"]
    data = measurement_to_json(m)
    assert data["large_files"] == {"big.py": 801}
    assert data["unavailable"] == {}


def test_timed_out_tool_is_stopped_at_the_slice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_SLOW", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_SLEEP", "5")
    finished = threading.Event()
    seen: list[ToolResult] = []

    def slow(root: Path, _cfg: Config, _shared: SharedInputs) -> ToolResult:
        result = run_tool("AGENT_PRACTICE_SPRAWL_SLOW", ("false",), [], root, 15)
        seen.append(result)
        finished.set()
        return result

    registry = [Source("slow", "fast", slow)]
    started = time.monotonic()
    _counts, _extra, unavailable, _runtimes, _skipped = run_sources(
        tmp_path, make_cfg(), False, 0.25, shared=empty_shared(), registry=registry
    )
    assert unavailable == {"slow": "timeout"}
    assert finished.wait(3)
    assert time.monotonic() - started < 1.5
    assert not seen[0].ok
    assert "timeout" in seen[0].error


def test_slice_timeout_keeps_a_tool_that_timed_out_on_its_own() -> None:
    early = runner._slice_timeout("lizard: timeout after 2s", 1.0, 10.0)
    assert early == "lizard: timeout after 2s"
    other = runner._slice_timeout("boom", 0.8, 0.8)
    assert other == "boom"
    assert runner._slice_timeout("curl: i/o timeout", 0.8, 0.8) == "curl: i/o timeout"


def test_slice_timeout_collapses_a_cutoff_at_the_deadline() -> None:
    assert runner._slice_timeout("python: timeout after 0.8s", 0.8, 0.8) == "timeout"
    late = "ctags: timeout, no time left in the source's slice"
    assert runner._slice_timeout(late, 0.81, 0.8) == "timeout"


def test_boundaries_honour_the_slice_deadline(tmp_path: Path) -> None:
    cfg = replace(
        make_cfg(),
        boundaries=(
            Boundary(
                "slow",
                (
                    sys.executable,
                    "-S",
                    "-c",
                    "import select; select.select([], [], [], 5)",
                ),
            ),
            Boundary("later", (sys.executable, "-S", "-c", "pass")),
        ),
    )
    started = time.monotonic()
    with tool_deadline(time.monotonic() + 0.15):
        results = run_boundaries(tmp_path, cfg, timeout=15)
    assert time.monotonic() - started < 1.5
    assert results["slow"].startswith("error:")
    assert "timeout" in results["slow"]
    assert results["later"].startswith("error:")


def test_boundaries_need_enough_budget_to_wait_for_graph_and_astgrep(
    tmp_path: Path,
) -> None:
    metric = FunctionMetric("a.py", "f", 20, 5, 1, 5)
    release = threading.Event()

    def producer(_root: Path, _cfg: Config, shared: SharedInputs) -> SourceResult:
        release.wait(5.0)
        shared.functions = [metric]
        return SourceResult(counts={}, extra={})

    def consumer(_root: Path, _cfg: Config, shared: SharedInputs) -> SourceResult:
        names = [m.name for m in shared.functions or []]
        return SourceResult(
            counts={"boundary-edges": dict.fromkeys(names, 1)}, extra={}
        )

    registry = [
        Source(
            "boundaries", "fast", consumer, ("boundary-edges",), ("graph", "astgrep")
        ),
        Source("graph", "fast", fixed("edges", {}), ("edges",)),
        Source("astgrep", "fast", producer),
    ]
    try:
        short = run_sources(
            tmp_path, make_cfg(), False, 0.08, shared=empty_shared(), registry=registry
        )
    finally:
        release.set()
    assert short.unavailable["astgrep"] == "timeout"
    assert "boundaries" in short.unavailable
    assert "boundary-edges" not in short.counts

    graph_done = threading.Event()

    def graph_then_signal(
        _root: Path, _cfg: Config, _shared: SharedInputs
    ) -> SourceResult:
        graph_done.set()
        return SourceResult(counts={"edges": {}}, extra={})

    def ready_producer(_root: Path, _cfg: Config, shared: SharedInputs) -> SourceResult:
        assert graph_done.wait(1.0)
        shared.functions = [metric]
        return SourceResult(counts={}, extra={})

    long_registry = [
        Source(
            "boundaries", "fast", consumer, ("boundary-edges",), ("graph", "astgrep")
        ),
        Source("graph", "fast", graph_then_signal, ("edges",)),
        Source("astgrep", "fast", ready_producer),
    ]
    long = run_sources(
        tmp_path, make_cfg(), False, 1.0, shared=empty_shared(), registry=long_registry
    )
    assert long.unavailable == {}
    assert long.counts["boundary-edges"] == {"f": 1}


def test_consumer_unavailable_when_producer_fails_or_is_not_run(
    tmp_path: Path,
) -> None:
    def failing(_root: Path, _cfg: Config, _shared: SharedInputs) -> ToolResult:
        return ToolResult(ok=False, stdout="", error="uvx: not found")

    registry = [
        Source("broken-user", "fast", fixed("a", {}), ("a",), requires=("producer",)),
        Source("full-user", "fast", fixed("b", {}), ("b",), requires=("costly",)),
        Source("producer", "fast", failing),
        Source("costly", "full", fixed("c", {})),
    ]
    counts, _extra, unavailable, _runtimes, _skipped = run_sources(
        tmp_path, make_cfg(), False, 5, shared=empty_shared(), registry=registry
    )
    assert unavailable == {
        "broken-user": "needs producer",
        "full-user": "needs costly",
        "producer": "uvx: not found",
    }
    assert counts == {}


def test_lizard_source_records_every_function_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    metrics = [
        FunctionMetric("a.py", "f", 16, 10, 1, 10),
        FunctionMetric("a.py", "g", 3, 10, 50, 60),
    ]
    monkeypatch.setattr(code_sources, "run_lizard", lambda _root, _paths: metrics)
    result = code_sources.lizard_source(tmp_path, make_cfg(), empty_shared())
    assert isinstance(result, SourceResult)
    assert result.extra == {ALL_IDS_PREFIX + "functions": ["a.py::f", "a.py::g"]}


def test_measure_counts_test_lines_only_in_a_matching_module(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo(
        {"a/x.py": "1\n", "tests/t.py": "t\nu\n", "tests/big.py": "v\n" * 900}
    )
    cfg = make_cfg(
        modules=(
            Module("tests", ("tests/**",), 10, "r"),
            Module("a", ("a/**",), 5, "r"),
        ),
    )
    m = measure(root, cfg, registry=[])
    assert m.module_lines == {"tests": 902, "a": 1, "unassigned": 0}
    assert m.large_files == {}
    bare = make_cfg(modules=(Module("a", ("a/**",), 5, "r"),))
    assert measure(root, bare, registry=[]).module_lines == {"a": 1, "unassigned": 0}


def test_run_sources_records_each_sources_runtime(tmp_path: Path) -> None:
    release = threading.Event()
    nap = threading.Event()

    def slow(_root: Path, _cfg: Config, _shared: SharedInputs) -> SourceResult:
        release.wait(10)
        return SourceResult(counts={}, extra={})

    def napping(_root: Path, _cfg: Config, _shared: SharedInputs) -> SourceResult:
        nap.wait(0.06)
        return SourceResult(counts={}, extra={})

    def failing(_root: Path, _cfg: Config, _shared: SharedInputs) -> ToolResult:
        return ToolResult(ok=False, stdout="", error="boom")

    registry = [
        Source("slow", "fast", slow),
        Source("napping", "fast", napping),
        Source("failing", "fast", failing),
    ]
    try:
        _counts, _extra, unavailable, runtimes, _skipped = run_sources(
            tmp_path, make_cfg(), False, 0.25, shared=empty_shared(), registry=registry
        )
    finally:
        release.set()
        nap.set()
    assert unavailable == {"slow": "timeout", "failing": "boom"}
    assert set(runtimes) == {"slow", "napping", "failing"}
    assert 0.05 <= runtimes["napping"] < 0.18
    assert runtimes["failing"] < runtimes["napping"]
    assert 0.18 <= runtimes["slow"] < 0.6


def test_measure_records_runtimes_and_line_counting(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"a.py": "x = 1\n"})
    m = measure(root, make_cfg(), registry=[Source("spy", "fast", fixed("s", {}))])
    assert set(m.runtimes) == {"spy", "lines"}
    assert all(seconds >= 0 for seconds in m.runtimes.values())
    data = measurement_to_json(m)
    assert data["runtimes"] == {k: round(v, 3) for k, v in m.runtimes.items()}


def test_graph_source_skips_a_package_with_an_overdeep_relative_import(
    git_repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    files = {
        "src/pkg/__init__.py": "",
        "src/pkg/a.py": "from pkg import b\n",
        "src/pkg/b.py": "VALUE = 1\n",
        "src/pkg/gap/inner/__init__.py": "",
        "src/pkg/gap/inner/sub/__init__.py": "",
        "src/pkg/gap/inner/sub/m.py": "from .... import x\n",
    }
    root = git_repo(files)
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_GRIMP", raising=False)
    modules = (Module(name="a", paths=("src/pkg/a.py",), budget_lines=0, reason="t"),)
    shared = SharedInputs(files=sorted(files), test_files=[])
    result = code_sources.graph_source(root, make_cfg(modules=modules), shared)
    assert isinstance(result, SourceResult)
    assert result.counts == {"edges": {"a -> unassigned : src/pkg/b.py": 1}}
    assert result.extra[GRAPH_NOTES] == [
        "Python package inner has a relative import above its top in "
        "src/pkg/gap/inner/sub/m.py; its imports are not read"
    ]


def test_cpp_and_python_edges_share_one_cycle(tmp_path: Path) -> None:
    from agent_practice_sprawl.readers.matches import Match

    for name in ("a", "b"):
        (tmp_path / name).mkdir()
    (tmp_path / "b/api.h").write_text("// public\n")
    (tmp_path / "a/main.cpp").write_text('#include "../b/api.h"\n')
    cfg = make_cfg(modules=tuple(Module(n, (n + "/**",), 50, n) for n in ("a", "b")))
    shared = SharedInputs(
        files=["a/main.cpp", "b/api.h", "b/x.py", "a/y.py"],
        test_files=[],
        edges=[FileEdge("b/x.py", "a/y.py")],
        matches=[Match("import-cpp-local", "a/main.cpp", 1, {"M": "../b/api.h"})],
    )
    result = design_sources.module_cycles_source(tmp_path, cfg, shared)
    assert isinstance(result, SourceResult)
    assert result.counts["module-cycles"] == {"a+b": 2}
