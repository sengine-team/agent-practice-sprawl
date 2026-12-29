"""Tests for the one edge check that judges imports against charters (plan 12)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline, Entry
from agent_practice_sprawl.checks.measurement import measure
from agent_practice_sprawl.checks.model import (
    SharedInputs,
    Source,
)
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.config import parse_config, residual_pair_id
from agent_practice_sprawl.edgecheck import check as edgecheck
from agent_practice_sprawl.edgecheck.check import (
    boundaries_source,
    edge_findings,
    rust_source,
)
from agent_practice_sprawl.edgecheck.edges import (
    Edge,
    cpp_edges,
    external_edges,
    shell_edges,
)
from agent_practice_sprawl.edgecheck.findings import (
    EDGE_SECTION,
    EDGE_SECTION_FULL,
    boundary_findings,
    edge_counts,
)
from agent_practice_sprawl.edgecheck.languages import module_langs
from agent_practice_sprawl.ratchet.seeding import seed_baseline
from agent_practice_sprawl.ratchet.update import (
    Acceptance,
    AcceptError,
    accept,
    improve,
)
from agent_practice_sprawl.readers.graph import FileEdge, edge_id, module_edges
from agent_practice_sprawl.readers.matches import Match
from agent_practice_sprawl.records import Measurement, SourceResult
from agent_practice_sprawl.shscan.tree import ShFile

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.edgecheck.edges import Lang
    from agent_practice_sprawl.findings import Finding

TODAY = date(2026, 11, 25)
HINT = "ask the accountable overseer to change the charter"


def module(name: str, extra: str = "") -> str:
    return (
        f'[[module]]\nname = "{name}"\npaths = ["src/{name}/**"]\n'
        f'budget_lines = 100\nreason = "r"\nowns = "The {name} job."\n{extra}'
    )


def config(*modules: str, head: str = "") -> Config:
    return parse_config("[growth]\n" + head + "".join(modules))


def exception(target: str, expires: str = "2027-02-01", tail: str = "") -> str:
    return (
        f'exceptions = [{{ import = "{target}", '
        f'reason = "this import goes away in plan X", expires = {expires}{tail} }}]\n'
    )


def ids(findings: list[Finding]) -> list[tuple[str, str]]:
    return [(f.kind, f.identity) for f in findings]


def test_import_outside_may_import_fails_with_owns_and_hint() -> None:
    cfg = config(module("a", 'may_import = ["b"]\n'), module("b"), module("c"))
    cfg = replace(cfg, section_severity={"module-budget": "warn"})
    edges = [
        Edge("src/a/x.py", "src/b/y.py", "python", 0),
        Edge("src/a/x.py", "src/c/z.py", "python", 4),
    ]
    [found] = boundary_findings(cfg, edges, TODAY)
    assert (found.kind, found.identity) == ("boundary", "src/a/x.py -> src/c/z.py")
    assert found.severity == "fail"
    assert '"The a job."' in found.detail
    assert "import from b" in found.detail
    assert found.detail.endswith(HINT)
    advisory = replace(cfg, section_severity={"boundary": "warn"})
    assert [f.severity for f in boundary_findings(advisory, edges, TODAY)] == ["warn"]


def test_import_of_non_public_file_fails() -> None:
    cfg = config(module("a"), module("b", 'public = ["src/b/__init__.py"]\n'))
    edges = [
        Edge("src/a/x.py", "src/b/__init__.py", "python", 0),
        Edge("src/a/x.py", "src/b/inner.py", "python", 0),
    ]
    [found] = boundary_findings(cfg, edges, TODAY)
    assert found.identity == "src/a/x.py -> src/b/inner.py"
    assert "use a public file of b (src/b/__init__.py)" in found.detail
    assert '"The b job."' in found.detail


def test_external_package_not_listed_fails() -> None:
    cfg = config(module("a", 'external = ["pypdf", "lodash"]\n'), module("b"))
    cfg = replace(cfg, section_severity={"accepted-cap": "warn"})
    matches = [
        Match("import-python", "src/a/x.py", 1, {"M": "requests.adapters"}),
        Match("import-python", "src/a/x.py", 2, {"M": "pypdf.pages"}),
        Match("import-python", "src/a/x.py", 3, {"M": "os.path"}),
        Match("import-python", "src/a/x.py", 4, {"M": ".sibling"}),
        Match("import-python", "src/a/x.py", 5, {"M": "b.thing"}),
        Match("import-ts", "src/a/y.ts", 1, {"M": "lodash/fp"}),
        Match("import-ts", "src/a/y.ts", 2, {"M": "@scope/pkg/sub"}),
        Match("import-ts", "src/a/y.ts", 3, {"M": "node:fs"}),
        Match("import-ts", "src/a/y.ts", 4, {"M": "./z"}),
        Match("surface-python", "src/a/x.py", 9, {"M": "requests"}),
    ]
    edges = external_edges(matches, {"b"})
    assert [(e.dst, e.line) for e in edges] == [
        ("requests", 1),
        ("pypdf", 2),
        ("lodash", 1),
        ("@scope/pkg", 2),
    ]
    found = boundary_findings(cfg, edges, TODAY)
    assert ids(found) == [
        ("boundary", "src/a/x.py -> requests"),
        ("boundary", "src/a/y.ts -> @scope/pkg"),
    ]
    assert all(f.severity == "fail" for f in found)
    assert "src/a/x.py:1" in found[0].detail
    assert "external package requests" in found[0].detail
    assert found[0].detail.endswith(HINT)
    assert boundary_findings(config(module("a")), edges, TODAY) == []


def test_layer_upward_import_fails() -> None:
    cfg = config(
        module("a", 'layer = "domain"\n'),
        module("b", 'layer = "app"\n'),
        module("c", 'layer = "core"\n'),
        module("d", 'layer = "domain"\n'),
        module("e"),
        head='[layers]\norder = ["app", "domain", "core"]\n',
    )
    edges = [
        Edge("src/a/x.py", target, "python", 0)
        for target in ("src/b/y.py", "src/c/y.py", "src/d/y.py", "src/e/y.py")
    ]
    [found] = boundary_findings(cfg, edges, TODAY)
    assert found.identity == "src/a/x.py -> src/b/y.py"
    assert "layer domain imports layer app above it" in found.detail
    assert found.detail.endswith(HINT)


def test_reexport_judged_on_named_module() -> None:
    """``from b import settings`` reads ``b/__init__.py``, even when it
    re-exports ``settings`` from c: the edge is judged on b, the module named."""
    cfg = config(
        module("a", 'may_import = ["b"]\n'),
        module("b", 'public = ["src/b/__init__.py"]\n'),
        module("c", 'public = ["src/c/__init__.py"]\n'),
    )
    edges = [Edge("src/a/x.py", "src/b/__init__.py", "python", 0)]
    assert boundary_findings(cfg, edges, TODAY) == []
    deep = [Edge("src/a/x.py", "src/c/settings.py", "python", 0)]
    [found] = boundary_findings(cfg, deep, TODAY)
    assert "import from b" in found.detail
    assert "use a public file of c" in found.detail


def test_stdlib_and_unassigned_and_tests_edges_skipped() -> None:
    cfg = config(
        module("a", "may_import = []\nexternal = []\n"),
        '[[module]]\nname = "tests"\npaths = ["tests/**"]\nbudget_lines = 0\n'
        'reason = "r"\n',
    )
    edges = [
        Edge("src/a/x.py", "other/z.py", "python", 0),
        Edge("other/z.py", "src/a/x.py", "python", 0),
        Edge("src/a/x.py", "tests/test_x.py", "python", 0),
        Edge("tests/test_x.py", "src/a/x.py", "python", 0),
        *external_edges(
            [Match("import-python", "src/a/x.py", 1, {"M": "json"})], set()
        ),
    ]
    assert boundary_findings(cfg, edges, TODAY) == []


def test_expired_exception_fails() -> None:
    cfg = config(
        module("a", "may_import = []\n" + exception("b.two", "2026-11-24")),
        module("b"),
    )
    edges = [Edge("src/a/x.py", "src/b/two.py", "python", 0)]
    [found] = boundary_findings(cfg, edges, TODAY)
    assert (found.kind, found.identity) == ("boundary-exception", "a: b.two")
    assert "expired on 2026-11-24" in found.detail
    assert '"The a job."' in found.detail
    assert found.detail.endswith(HINT)


def test_unmatched_exception_fails() -> None:
    cfg = config(module("a", "may_import = []\n" + exception("b.gone")), module("b"))
    edges = [Edge("src/a/x.py", "src/b/two.py", "python", 0)]
    found = boundary_findings(cfg, edges, TODAY)
    assert ids(found) == [
        ("boundary", "src/a/x.py -> src/b/two.py"),
        ("boundary-exception", "a: b.gone"),
    ]
    assert "matches no import" in found[1].detail
    narrowed = config(
        module(
            "a", "may_import = []\n" + exception("b.two", tail=', from = "src/a/y.py"')
        ),
        module("b"),
    )
    assert ids(boundary_findings(narrowed, edges, TODAY)) == [
        ("boundary", "src/a/x.py -> src/b/two.py"),
        ("boundary-exception", "a: b.two"),
    ]


@pytest.mark.parametrize(
    ("target", "edge"),
    [
        ("b.two", Edge("src/a/x.py", "src/b/two.py", "python", 0)),
        ("b", Edge("src/a/x.py", "src/b/__init__.py", "python", 0)),
        ("src/b/two.ts", Edge("src/a/x.ts", "src/b/two.ts", "ts", 0)),
        ("src/b/two.sh", Edge("src/a/x.sh", "src/b/two.sh", "shell", 0)),
        ("crate::b::two", Edge("src/a/x.rs", "src/b/two.rs", "rust", 0)),
        ("crate::b", Edge("src/a/x.rs", "src/b/mod.rs", "rust", 0)),
        ("pypdf", Edge("src/a/x.py", "pypdf", "python", 3, external=True)),
    ],
)
def test_matching_exception_passes(target: str, edge: Edge) -> None:
    cfg = config(
        module("a", "may_import = []\nexternal = []\n" + exception(target)),
        module("b"),
    )
    assert boundary_findings(cfg, [edge], TODAY) == []


def test_shell_source_edge_checked_like_imports() -> None:
    cfg = config(module("a", 'may_import = ["b"]\n'), module("b"), module("c"))
    scan = {
        "src/a/run.sh": ShFile(
            "src/a/run.sh", ("src/b/ok.sh", "src/c/lib.sh"), ((7, "$dir/x.sh"),), (), ()
        ),
        "src/a/bad.sh": ShFile("src/a/bad.sh", (), (), (), (), error="1:4: oops"),
    }
    edges, warnings = shell_edges(scan)
    assert edges == [
        Edge("src/a/run.sh", "src/b/ok.sh", "shell", 0),
        Edge("src/a/run.sh", "src/c/lib.sh", "shell", 0),
    ]
    assert ids(boundary_findings(cfg, edges, TODAY)) == [
        ("boundary", "src/a/run.sh -> src/c/lib.sh")
    ]
    assert ids(warnings) == [
        ("boundary", "src/a/bad.sh"),
        ("boundary", "src/a/run.sh:7"),
    ]
    assert all(w.severity == "warn" for w in warnings)
    assert "shfmt cannot read it: 1:4: oops" in warnings[0].detail
    assert "unresolved source $dir/x.sh" in warnings[1].detail


def _measured(counts: dict[str, int]) -> Measurement:
    return Measurement(
        module_lines={},
        counts={EDGE_SECTION: counts},
        extra={},
        large_files={},
        unavailable={},
        sections_by_source={"boundaries": [EDGE_SECTION]},
    )


def test_cross_module_count_ratchets() -> None:
    cfg = config(module("a", 'may_import = ["b"]\n'), module("b"))
    edges = [
        Edge("src/a/x.py", "src/b/y.py", "python", 0),
        Edge("src/a/w.py", "src/b/y.py", "python", 0),
        Edge("src/a/w.py", "src/b/y.py", "python", 0),
        Edge("src/a/w.py", "src/a/x.py", "python", 0),
        Edge("src/a/w.py", "other/z.py", "python", 0),
        Edge("src/a/w.py", "pypdf", "python", 1, external=True),
    ]
    counts = edge_counts(cfg, edges)
    assert counts == {"a->b": 2}
    assert edge_counts(config(module("a"), module("b")), edges) == {}
    # A pair counts when either side has a boundary charter.
    target_only = config(module("a"), module("b", "may_import = []\n"))
    assert edge_counts(target_only, edges) == {"a->b": 2}
    base = Baseline(sections={EDGE_SECTION: {"a->b": Entry(value=2)}})
    assert compare(_measured(counts), base, cfg) == []
    [rose] = compare(_measured({"a->b": 3}), base, cfg)
    assert (rose.kind, rose.identity, rose.severity) == (EDGE_SECTION, "a->b", "warn")
    assert compare(_measured({"a->b": 1}), base, cfg) == []


def test_source_rows_become_check_findings(
    git_repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing shfmt is a shell warning; Python edges are still judged."""
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_SHFMT", "false")
    root = git_repo({"src/a/run.sh": "echo\n", "src/a/x.py": "", "src/b/y.py": ""})
    cfg = config(module("a", "may_import = []\n"), module("b"))
    shared = SharedInputs(
        files=["src/a/run.sh", "src/a/x.py", "src/b/y.py"],
        test_files=[],
        edges=[FileEdge("src/a/x.py", "src/b/y.py")],
        matches=[],
    )
    result = boundaries_source(root, cfg, shared)
    assert result.counts == {EDGE_SECTION: {"a->b": 1}}
    assert result.skipped == (EDGE_SECTION,)
    found = edge_findings(replace(_measured({}), extra=result.extra))
    assert ids(found) == [
        ("boundary", "src/a/x.py -> src/b/y.py"),
        ("tool-unavailable", "shell"),
    ]


def test_unmatched_judged_only_for_languages_scanned() -> None:
    """A shell exception is not unmatched when shfmt is missing, nor a Rust
    third-party one in a fast run that reads no Rust."""
    cfg = config(
        module("a", "may_import = []\n" + exception("src/b/two.sh")),
        module("r", exception("serde")),
        module("b"),
    )
    present = module_langs(cfg, ["src/a/run.sh", "src/r/lib.rs", "src/b/two.sh"])
    no_shfmt = boundary_findings(
        cfg, [], TODAY, scanned={"python", "ts"}, present=present
    )
    assert no_shfmt == []
    fast = boundary_findings(
        cfg, [], TODAY, scanned={"python", "ts", "shell"}, present=present
    )
    assert ids(fast) == [("boundary-exception", "a: src/b/two.sh")]
    full = boundary_findings(cfg, [], TODAY, scanned={"rust"}, present=present)
    assert ids(full) == [("boundary-exception", "r: serde")]


def test_scripts_of_every_module_are_scanned_once_a_charter_exists(
    git_repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_SHFMT", "false")
    root = git_repo({"src/c/run.sh": "echo\n", "src/a/x.py": ""})
    shared = SharedInputs(files=["src/a/x.py", "src/c/run.sh"], test_files=[])
    charted = config(module("a", "may_import = []\n"), module("c"))
    found = edge_findings(
        replace(_measured({}), extra=boundaries_source(root, charted, shared).extra)
    )
    assert ids(found) == [("tool-unavailable", "shell")]
    plain = boundaries_source(root, config(module("a"), module("c")), shared)
    # No charter: skipped, so no empty section is stored before the first one.
    assert (plain.counts, plain.extra, plain.skipped) == ({}, {}, (EDGE_SECTION,))

    rust = rust_source(root, config(module("a"), module("c")), shared)
    assert rust == SourceResult(counts={}, extra={}, skipped=(EDGE_SECTION_FULL,))


def test_empty_legacy_rust_section_reseeds_once() -> None:
    """A legacy empty ``boundary-edges-full`` takes the first charter's crossings."""
    m = Measurement(
        module_lines={},
        counts={EDGE_SECTION: {}, EDGE_SECTION_FULL: {"a->b": 1}},
        extra={},
        large_files={},
        unavailable={},
        sections_by_source={
            "boundaries": [EDGE_SECTION],
            "boundaries-rust": [EDGE_SECTION_FULL],
        },
    )
    legacy = Baseline(
        sections={EDGE_SECTION: {}, EDGE_SECTION_FULL: {}}, boundary_rule=0
    )
    seeded, found = seed_baseline(legacy, m, config(module("a", IMPORTS), module("b")))
    assert seeded.sections[EDGE_SECTION_FULL] == {"a->b": Entry(1)}
    assert seeded.sections[EDGE_SECTION] == {}
    assert seeded.boundary_rule == 1
    assert ids(found) == [("baseline", EDGE_SECTION_FULL)]


IMPORTS = 'may_import = ["b"]\n'
CONSUMERS = 'consumers = ["a"]\n'
PUBLIC = 'public = ["src/b/api.*"]\n'
LAYERS = '[layers]\norder = ["high", "low"]\n'
PAIR = residual_pair_id("a", "b")


@pytest.mark.parametrize(
    ("allowed", "visible", "consumer", "layer", "filename", "kept"),
    [
        (IMPORTS, PUBLIC, CONSUMERS, "", "api.py", False),
        ("", PUBLIC, CONSUMERS, "", "api.py", True),
        ("may_import = []\n", PUBLIC, CONSUMERS, "", "api.py", True),
        ('may_import = ["c"]\n', PUBLIC, CONSUMERS, "", "api.py", True),
        (IMPORTS, "", CONSUMERS, "", "api.py", True),
        (IMPORTS, "public = []\n", CONSUMERS, "", "api.py", True),
        (IMPORTS, PUBLIC, "", "", "api.py", True),
        (IMPORTS, PUBLIC, "consumers = []\n", "", "api.py", True),
        (IMPORTS, PUBLIC, 'consumers = ["c"]\n', "", "api.py", True),
        (IMPORTS, PUBLIC, CONSUMERS, 'layer = "low"\n', "api.py", True),
        (IMPORTS, PUBLIC, CONSUMERS, 'layer = "high"\n', "api.py", False),
        (IMPORTS, PUBLIC, CONSUMERS, "", "private.py", True),
    ],
)
def test_only_a_declared_public_crossing_skips_the_ratchets(
    allowed: str, visible: str, consumer: str, layer: str, filename: str, *, kept: bool
) -> None:
    cfg = config(
        module("a", allowed + layer + exception("b.private")),
        module("b", visible + consumer + 'layer = "high"\n'),
        module("c"),
        head=LAYERS,
    )
    src, dst = "src/a/caller.py", f"src/b/{filename}"
    crossing = Edge(src, dst, "python", 0)
    assert module_edges([FileEdge(src, dst)], cfg) == (
        {edge_id("a", "b", dst): [src]} if kept else {}
    )
    aggregate = PAIR if filename == "private.py" else "a->b"
    assert edge_counts(cfg, [crossing]) == ({aggregate: 1} if kept else {})
    if filename == "private.py":
        assert boundary_findings(cfg, [crossing], TODAY) == []


@pytest.mark.parametrize(
    ("lang", "suffix"),
    [("python", "py"), ("ts", "ts"), ("shell", "sh"), ("rust", "rs")],
)
@pytest.mark.parametrize("section", [EDGE_SECTION, EDGE_SECTION_FULL])
def test_public_to_private_swap_has_no_legacy_credit(
    lang: Lang, suffix: str, section: str
) -> None:
    cfg = config(module("a", IMPORTS), module("b", PUBLIC + CONSUMERS))
    src = f"src/a/caller.{suffix}"
    public = Edge(src, f"src/b/api.{suffix}", lang, 0)
    private = Edge(src, f"src/b/private.{suffix}", lang, 0)
    old = Baseline(sections={section: {"a->b": Entry(1)}})
    measured = replace(
        _measured({}),
        counts={section: edge_counts(cfg, [public])},
        sections_by_source={"boundary-source": [section]},
    )
    assert compare(measured, old, cfg) == []
    assert improve(old, measured).sections[section] == {}
    swapped = replace(measured, counts={section: edge_counts(cfg, [private])})
    for base in (old, Baseline(sections={}), Baseline(sections={section: {}})):
        seeded, _ = seed_baseline(base, swapped, cfg)
        [found] = compare(swapped, seeded, cfg)
        assert (found.kind, found.identity) == (section, PAIR)
    assert edge_counts(cfg, [private, public, private]) == {PAIR: 1}


def test_partial_boundary_scans_keep_existing_debt(
    git_repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = git_repo({"src/a/run.sh": "echo\n", "src/a/lib.rs": "", "Cargo.toml": ""})
    cfg = config(module("a", IMPORTS), module("b", PUBLIC + CONSUMERS))
    old = Baseline(
        sections={
            s: {PAIR: Entry(1), "b->a": Entry(1)}
            for s in (EDGE_SECTION, EDGE_SECTION_FULL)
        }
    )

    def graph(_root: Path, _cfg: Config, shared: SharedInputs) -> SourceResult:
        shared.edges = [
            FileEdge("src/a/main.ts", "src/b/api.ts"),
            FileEdge("src/a/main.ts", "src/b/private1.ts"),
            FileEdge("src/a/main.ts", "src/b/private2.ts"),
        ]
        return SourceResult({}, {})

    registry = [
        Source("graph", "fast", graph),
        Source("boundaries", "fast", boundaries_source, (EDGE_SECTION,), ("graph",)),
        Source("boundaries-rust", "full", rust_source, (EDGE_SECTION_FULL,)),
    ]
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_SHFMT", "false")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_CARGO", "/nonexistent/cargo")
    for full in (False, True):
        measured = measure(root, cfg, full=full, registry=registry)
        assert improve(old, measured) == old
        aggregate = [f for f in compare(measured, old, cfg) if f.kind == EDGE_SECTION]
        assert ids(aggregate) == [(EDGE_SECTION, PAIR)]
        counts = {EDGE_SECTION: {**measured.counts[EDGE_SECTION], "c->b": 1}}
        first = replace(measured, counts=counts)
        fresh = Baseline(sections={})
        seeded, _ = seed_baseline(fresh, first, cfg)
        assert EDGE_SECTION not in seeded.sections
        assert ids(
            [f for f in compare(first, seeded, cfg) if f.kind == EDGE_SECTION]
        ) == [
            (EDGE_SECTION, PAIR),
        ]
        assert ("tool-unavailable", "shell") in ids(edge_findings(measured))
        with pytest.raises(AcceptError, match="was not completely measured"):
            accept(
                old,
                measured,
                EDGE_SECTION,
                PAIR,
                Acceptance("keep this debt until migration", TODAY),
            )
        assert ("boundaries-rust" in measured.unavailable) == full


def test_shell_and_rust_sources_count_only_residual_edges(
    git_repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = git_repo({"src/a/run.sh": "echo\n", "src/a/lib.rs": "", "Cargo.toml": ""})
    cfg = config(module("a", IMPORTS), module("b", PUBLIC + CONSUMERS))
    shared = SharedInputs(files=["src/a/run.sh", "src/a/lib.rs"], test_files=[])
    monkeypatch.setattr(
        edgecheck,
        "scan_shell",
        lambda *_: {
            "src/a/run.sh": ShFile(
                "src/a/run.sh", ("src/b/api.sh", "src/b/private.sh"), (), (), ()
            ),
        },
    )
    monkeypatch.setattr(
        edgecheck,
        "rust_edges",
        lambda *_: [
            Edge("src/a/lib.rs", "src/b/api.rs", "rust", 0),
            Edge("src/a/lib.rs", "src/b/private.rs", "rust", 0),
        ],
    )
    fast, full = boundaries_source(root, cfg, shared), rust_source(root, cfg, shared)
    assert isinstance(full, SourceResult)
    assert fast.counts == {EDGE_SECTION: {PAIR: 1}}
    assert full.counts == {EDGE_SECTION_FULL: {PAIR: 1}}
    found = edge_findings(replace(_measured({}), extra={**fast.extra, **full.extra}))
    assert ids(found) == [
        ("boundary", "src/a/run.sh -> src/b/private.sh"),
        ("boundary", "src/a/lib.rs -> src/b/private.rs"),
    ]


def test_cpp_quoted_includes_are_judged_against_public(tmp_path: Path) -> None:
    for name in ("src/a/x.cpp", "src/b/api.h", "src/b/detail.h"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    cfg = config(module("a"), module("b", 'public = ["src/b/api.h"]\n'))
    matches = [
        Match("import-cpp-local", "src/a/x.cpp", line, {"M": header})
        for line, header in ((1, "../b/api.h"), (2, "../b/detail.h"), (3, "gen.h"))
    ]
    edges = cpp_edges(
        tmp_path,
        cfg,
        [*matches, Match("import-cpp", "src/a/x.cpp", 4, {"M": "vector"})],
    )
    assert edges == [
        Edge("src/a/x.cpp", "src/b/api.h", "cpp", 1),
        Edge("src/a/x.cpp", "src/b/detail.h", "cpp", 2),
    ]
    [found] = boundary_findings(cfg, edges, TODAY)
    assert found.identity == "src/a/x.cpp -> src/b/detail.h"
    assert "use a public file of b (src/b/api.h)" in found.detail
