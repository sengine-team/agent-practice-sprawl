from __future__ import annotations

import subprocess
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline, Entry, load_baseline, save_baseline
from agent_practice_sprawl.checks import (
    code_sources,
    measurement as measure_module,
)
from agent_practice_sprawl.checks.measurement import measure
from agent_practice_sprawl.checks.model import SharedInputs, Source
from agent_practice_sprawl.checks.registry import REGISTRY
from agent_practice_sprawl.checks.runner import run_sources
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.commands.config_history import config_changes
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.commands.report import info_notes, render_text
from agent_practice_sprawl.config import Config, Mode, Module, load_config
from agent_practice_sprawl.config.model import Hygiene
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.init.scaffold import detected_charters
from agent_practice_sprawl.ratchet.carry import follow_moves
from agent_practice_sprawl.ratchet.seeding import seed_baseline
from agent_practice_sprawl.ratchet.update import improve
from agent_practice_sprawl.readers.capabilities import load_capabilities
from agent_practice_sprawl.readers.graph import GRAPH_NOTES, GRAPH_RULE, FileEdge
from agent_practice_sprawl.readers.matches import Match
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.records import Measurement, SourceResult
from agent_practice_sprawl.scope import signals, signals as scope
from agent_practice_sprawl.scope.findings import REFACTOR_ADVICE, scope_findings
from agent_practice_sprawl.scope.measurement import (
    CLUSTER_RATIO_KEY,
    CLUSTER_RATIO_REASON_KEY,
    COCHANGE_NOTE_KEY,
    COCHANGE_SECTION,
    COCHANGE_SKIPPED,
    LINKED_PREFIX_KEY,
    SCOPE_SECTIONS,
    ScopeInputs,
    scope_counts,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

type GitRepo = Callable[[dict[str, str]], Path]

CAPS = load_capabilities()
CHARTER = "Serve the shop API"


def make_cfg(*modules: Module, mode: Mode = "observe") -> Config:
    return Config(
        mode=mode,
        source=("**",),
        tests=("tests/**",),
        modules=modules,
        cyclomatic_limit=15,
        warn_lines=800,
        dup_min_lines=12,
        rejected=(),
        boundaries=(),
        hygiene=Hygiene((), False, None),
        generated=("**/gen_*.py",),
        vendor=("vendor/**",),
    )


def module(name: str, *, owns: str | None = None, **charter: tuple[str, ...]) -> Module:
    return Module(
        name=name,
        paths=(f"{name}/**",),
        budget_lines=0,
        reason="r",
        owns=owns,
        capabilities=charter.get("capabilities"),
        consumers=charter.get("consumers"),
    )


def imports(path: str, name: str) -> Match:
    return Match(rule="import-python", path=path, line=1, captures={"M": name})


def export(path: str, line: int = 1) -> Match:
    return Match(rule="surface-export-python", path=path, line=line, captures={})


def make_b(sections: Mapping[str, Mapping[str, int]]) -> Baseline:
    return Baseline(
        sections={
            name: {ident: Entry(value) for ident, value in ids.items()}
            for name, ids in sections.items()
        }
    )


EMPTY_SCOPE_VALUES: dict[str, dict[str, int]] = {
    **{s: {} for s in SCOPE_SECTIONS},
    "module-cluster": {"svc::clusters": 0, "web::clusters": 0},
}
EMPTY_SCOPE = make_b(EMPTY_SCOPE_VALUES)


def scope_m(
    cfg: Config,
    *,
    files: Sequence[str] = (),
    edges: Sequence[FileEdge] = (),
    matches: Sequence[Match] = (),
    baseline: Baseline | None = EMPTY_SCOPE,
    unpackaged: Sequence[str] = (),
) -> Measurement:
    counts, extra = scope_counts(
        cfg, ScopeInputs(files, edges, matches, CAPS, baseline, unpackaged)
    )
    return Measurement(
        module_lines={},
        counts=counts,
        extra=extra,
        large_files={},
        unavailable={},
        sections_by_source={"scope": list(SCOPE_SECTIONS)},
    )


def kinds(findings: Sequence[Finding]) -> list[tuple[str, str, str]]:
    return [(f.kind, f.identity, f.severity) for f in findings]


def test_new_network_import_in_charterless_module_fails() -> None:
    cfg = replace(
        make_cfg(module("svc"), module("unassigned")),
        section_severity={
            "module-budget": "warn",
            "redesign-due": "warn",
            "accepted-cap": "warn",
        },
    )
    m = scope_m(cfg, files=["svc/a.py"], matches=[imports("svc/a.py", "requests")])
    assert m.counts["module-capability"] == {"svc::network": 1}
    findings = compare(m, EMPTY_SCOPE, cfg)
    assert kinds(findings) == [
        ("module-capability", "svc::network", "fail"),
        ("no-charter", "svc", "warn"),
    ]
    assert "network" in findings[0].detail


def test_capability_in_charter_no_finding() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER, capabilities=("network",)))
    m = scope_m(cfg, files=["svc/a.py"], matches=[imports("svc/a.py", "requests")])
    assert m.counts["module-capability"] == {}
    assert compare(m, EMPTY_SCOPE, cfg) == []


def test_consumer_in_charter_no_finding() -> None:
    cfg = make_cfg(
        module("svc", owns=CHARTER, consumers=("web",)), module("web", owns=CHARTER)
    )
    edge = FileEdge("web/v.py", "svc/a.py")
    m = scope_m(cfg, files=["svc/a.py", "web/v.py"], edges=[edge])
    assert m.counts["module-consumer"] == {}
    cfg = make_cfg(module("svc", owns=CHARTER), module("web", owns=CHARTER))
    m = scope_m(cfg, files=["svc/a.py", "web/v.py"], edges=[edge])
    assert m.counts["module-consumer"] == {"svc::web": 1}


def test_consumer_scope_classifies_each_edge_path_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = make_cfg(module("svc"), module("web"), module("other"))
    paths = ["svc/a.py", "web/v.py", "other/b.py"]
    edges = [FileEdge(paths[1], paths[0]), FileEdge(paths[2], paths[0])]
    original = scope.module_of
    classified: list[str] = []

    def classify(config: Config, path: str) -> str:
        classified.append(path)
        return original(config, path)

    monkeypatch.setattr(signals, "module_of", classify)
    m = scope_m(cfg, files=paths, edges=edges)
    assert m.counts["module-consumer"] == {"svc::other": 1, "svc::web": 1}
    assert sorted(classified) == sorted(paths)


@pytest.mark.parametrize(
    ("mode", "severity"), [("enforce", "fail"), ("observe", "warn")]
)
def test_score_three_gives_refactor_due_fail_in_enforce_warn_in_observe(
    mode: Mode, severity: str
) -> None:
    cfg = make_cfg(module("svc", owns=CHARTER), module("web", owns=CHARTER), mode=mode)
    m = scope_m(
        cfg,
        files=["svc/a.py", "web/v.py"],
        edges=[FileEdge("web/v.py", "svc/a.py")],
        matches=[imports("svc/a.py", "requests")],
    )
    findings = compare(m, EMPTY_SCOPE, cfg)
    due = [f for f in findings if f.kind == "refactor-due"]
    assert [(f.identity, f.severity) for f in due] == [("svc", severity)]
    assert "capability network (2)" in due[0].detail
    assert "consumer web (1)" in due[0].detail
    assert due[0].detail.startswith("score 3: ")
    assert due[0].detail.endswith(
        "Stop adding to this module. Use refactor-into-modules, "
        "or have the accountable overseer widen the charter in agent-practice-sprawl.toml."
    )
    assert due[0].detail.endswith(REFACTOR_ADVICE)


def test_score_below_three_gives_no_refactor_due() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER), mode="enforce")
    m = scope_m(cfg, files=["svc/a.py"], matches=[imports("svc/a.py", "requests")])
    assert [f.kind for f in scope_findings(m, cfg, compare(m, EMPTY_SCOPE, cfg))] == []


def test_each_signal_scores_its_points() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER), module("web", owns=CHARTER))
    m = Measurement(
        module_lines={},
        counts={
            "module-surface": {"svc::export": 5, "svc::route": 1, "svc::cli": 1},
            "module-prefixes": {"svc::svc/load": 1, "svc::svc/save": 1},
            "module-consumer": {"web::svc": 1},
            COCHANGE_SECTION: {"svc/a.py <> web/b.py": 1},
            "module-cluster": {},
            "module-capability": {},
        },
        extra={CLUSTER_RATIO_KEY: ["svc"]},
        large_files={},
        unavailable={},
        sections_by_source={
            "scope": list(SCOPE_SECTIONS),
            "cochange": [COCHANGE_SECTION],
        },
    )
    b = make_b({**EMPTY_SCOPE_VALUES, "module-surface": {"svc::export": 5}})
    found = {f.identity: f for f in compare(m, b, cfg) if f.kind == "refactor-due"}
    # svc: cluster ratio 2, surface 1 (two new kinds, one signal), prefixes 1,
    # co-change 1. web: consumer 1, co-change 1.
    assert set(found) == {"svc"}
    assert found["svc"].detail.startswith("score 5: ")
    for part in (
        "clusters (2)",
        "public surface cli, route (1)",
        "prefix groups svc/load, svc/save (1)",
    ):
        assert part in found["svc"].detail
    assert "co-change svc/a.py <> web/b.py (1)" in found["svc"].detail


def test_new_cluster_scores_two_and_charterless_modules_are_skipped() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER), module("tests"), module("unassigned"))
    files = [f"svc/{n}.py" for n in "abcdef"] + ["tests/t.py", "top.py"]
    edges = [
        FileEdge("svc/a.py", "svc/b.py"),
        FileEdge("svc/b.py", "svc/c.py"),
        FileEdge("svc/d.py", "svc/e.py"),
        FileEdge("svc/e.py", "svc/f.py"),
        FileEdge("svc/c.py", "svc/d.py"),
    ]
    b = make_b({**EMPTY_SCOPE_VALUES, "module-cluster": {"svc::clusters": 1}})
    m = scope_m(cfg, files=files, edges=edges[:4], baseline=b)
    assert m.counts["module-cluster"] == {"svc::clusters": 2}
    findings = compare(m, b, cfg)
    assert kinds(findings) == [("module-cluster", "svc::clusters", "warn")]
    assert [f.kind for f in scope_findings(m, cfg, compare(m, b, cfg))] == []


def test_cluster_value_holds_baseline_unless_signal_fires() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER))
    files = [f"svc/{n}.py" for n in "abcdef"]
    two = [
        FileEdge("svc/a.py", "svc/b.py"),
        FileEdge("svc/b.py", "svc/c.py"),
        FileEdge("svc/d.py", "svc/e.py"),
        FileEdge("svc/e.py", "svc/f.py"),
    ]
    b = make_b({**EMPTY_SCOPE_VALUES, "module-cluster": {"svc::clusters": 2}})
    m = scope_m(cfg, files=files, edges=two, baseline=b)
    assert m.counts["module-cluster"] == {"svc::clusters": 2}
    one = [*two, FileEdge("svc/c.py", "svc/d.py")]
    m = scope_m(cfg, files=files, edges=one, baseline=b)
    assert m.counts["module-cluster"] == {"svc::clusters": 1}
    b = make_b({**EMPTY_SCOPE_VALUES, "module-cluster": {"svc::clusters": 1}})
    m = scope_m(cfg, files=files, edges=two, baseline=b)
    assert m.counts["module-cluster"] == {"svc::clusters": 2}


def test_cluster_ratio_scores_without_a_finding() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER))
    files = [f"svc/{n}.py" for n in "abcde"]  # 5 isolated files: ratio 1.0
    m = scope_m(cfg, files=files, matches=[imports("svc/a.py", "requests")])
    assert m.extra[CLUSTER_RATIO_KEY] == ["svc"]
    assert m.counts["module-cluster"] == {"svc::clusters": 0}
    found = scope_findings(m, cfg, compare(m, EMPTY_SCOPE, cfg))
    assert [(f.kind, f.identity) for f in found] == [("refactor-due", "svc")]
    assert "clusters (2)" in found[0].detail


def test_cluster_ratio_reason_is_printed_in_refactor_due() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER))
    files = [f"svc/{n}.py" for n in "abcde"]
    m = scope_m(cfg, files=files, matches=[imports("svc/a.py", "requests")])
    found = scope_findings(m, cfg, compare(m, EMPTY_SCOPE, cfg))
    assert "clusters (2): 5 clusters over 5 files (ratio 1.00)" in found[0].detail


def test_module_of_only_unpackaged_files_gets_no_ratio_points() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER))
    files = [f"svc/{n}.py" for n in "abcde"]
    m = scope_m(
        cfg,
        files=files,
        matches=[imports("svc/a.py", "requests")],
        unpackaged=files,
    )
    assert m.extra[CLUSTER_RATIO_KEY] == []
    assert scope_findings(m, cfg, compare(m, EMPTY_SCOPE, cfg)) == []


def test_mixed_module_counts_only_packaged_files() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER))
    packaged = [f"svc/p{n}.py" for n in "abc"]
    loose = [f"svc/z{n}.py" for n in "abcde"]
    edges = [FileEdge(packaged[0], packaged[1]), FileEdge(packaged[1], packaged[2])]
    m = scope_m(
        cfg,
        files=[*packaged, *loose],
        edges=edges,
        matches=[imports("svc/pa.py", "requests")],
        baseline=None,
        unpackaged=loose,
    )
    assert m.extra[CLUSTER_RATIO_KEY] == []
    assert m.counts["module-cluster"] == {"svc::clusters": 1}


def test_ratio_rule_does_not_unhold_the_cluster_count() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER))
    big = [f"svc/b{n}.py" for n in "abc"]
    files = [*big, *[f"svc/s{n}.py" for n in "abcdefgh"]]
    edges = [FileEdge(big[0], big[1]), FileEdge(big[1], big[2])]
    b = make_b({**EMPTY_SCOPE_VALUES, "module-cluster": {"svc::clusters": 0}})
    m = scope_m(cfg, files=files, edges=edges, baseline=b)
    assert m.extra[CLUSTER_RATIO_KEY] == ["svc"]
    assert m.counts["module-cluster"] == {"svc::clusters": 0}
    assert compare(m, b, cfg) == []


def test_one_file_module_skips_clusters() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER))
    m = scope_m(cfg, files=["svc/a.py", "svc/b.rs"])
    assert m.counts["module-cluster"] == {"svc::clusters": 0}
    assert m.extra.get(CLUSTER_RATIO_KEY, []) == []


def test_surface_value_holds_baseline_unless_signal_fires() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER))
    b = make_b({**EMPTY_SCOPE_VALUES, "module-surface": {"svc::export": 10}})

    def counted(n: int) -> dict[str, int]:
        matches = [export("svc/a.py", line) for line in range(n)]
        return scope_m(cfg, files=["svc/a.py"], matches=matches, baseline=b).counts[
            "module-surface"
        ]

    assert counted(13) == {"svc::export": 10}
    assert counted(14) == {"svc::export": 14}
    assert counted(8) == {"svc::export": 8}


def test_first_surface_of_a_judged_module_is_a_new_kind() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER))
    m = scope_m(cfg, files=["svc/a.py"], matches=[export("svc/a.py")])
    assert m.counts["module-surface"] == {"svc::export": 1}
    assert kinds(compare(m, EMPTY_SCOPE, cfg)) == [
        ("module-surface", "svc::export", "warn")
    ]


def test_prefix_groups_need_two_groups_in_one_folder() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER))
    one = [f"svc/load_{n}.sh" for n in "abc"]
    m = scope_m(cfg, files=one)
    assert m.counts["module-prefixes"] == {}
    two = [*one, *(f"svc/save_{n}.sh" for n in "abc"), "svc/gen_x.py"]
    m = scope_m(cfg, files=two)
    assert m.counts["module-prefixes"] == {"svc::svc/load": 1, "svc::svc/save": 1}


def test_generated_and_vendor_files_are_left_out() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER))
    m = scope_m(
        cfg,
        files=["svc/gen_a.py", "svc/b.py"],
        matches=[imports("svc/gen_a.py", "requests"), export("svc/gen_a.py")],
    )
    assert m.counts["module-capability"] == {}
    assert m.counts["module-surface"] == {}


def test_no_charter_skips_tests_and_unassigned_and_blank_owns_warns() -> None:
    cfg = make_cfg(module("svc", owns="  "), module("tests"), module("unassigned"))
    m = scope_m(cfg)
    assert kinds(scope_findings(m, cfg, compare(m, EMPTY_SCOPE, cfg))) == [
        ("no-charter", "svc", "warn")
    ]


def test_improve_drops_but_never_adds_scope_entries() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER), module("web", owns=CHARTER))
    b = make_b(
        {
            **EMPTY_SCOPE_VALUES,
            "module-capability": {"svc::network": 1},
            "module-consumer": {"svc::web": 1},
            "module-cluster": {"svc::clusters": 2},
            "module-surface": {"svc::export": 4},
        }
    )
    files = ["svc/a.py", "svc/b.py", "svc/c.py", "web/v.py"]
    m = scope_m(
        cfg,
        files=files,
        edges=[FileEdge("svc/a.py", "svc/b.py"), FileEdge("svc/b.py", "svc/c.py")],
        matches=[imports("svc/a.py", "subprocess"), export("svc/a.py")],
        baseline=b,
    )
    new = improve(b, m)
    values = {
        name: {ident: e.value for ident, e in ids.items()}
        for name, ids in new.sections.items()
    }
    assert values["module-capability"] == {}  # network dropped, subprocess not added
    assert values["module-consumer"] == {}
    assert values["module-cluster"] == {"svc::clusters": 1}
    assert values["module-surface"] == {"svc::export": 1}


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


SVC_TOML = (
    '[growth]\nmode = "observe"\n\n'
    '[[module]]\nname = "svc"\npaths = ["svc/**"]\nbudget_lines = 100\n'
    'reason = "r"\nowns = "Serve the shop API"\ncapabilities = ["subprocess"]\n'
    "consumers = []\n"
)


def test_charter_widening_reported_as_config_change(git_repo: GitRepo) -> None:
    root = git_repo({"agent-practice-sprawl.toml": SVC_TOML})
    (root / "agent-practice-sprawl.toml").write_text(
        SVC_TOML.replace('["subprocess"]', '["subprocess", "network"]').replace(
            "consumers = []", 'consumers = ["app"]'
        ),
        encoding="utf-8",
    )
    assert config_changes(root) == [
        Finding(
            "config-change",
            "module.svc.capabilities",
            '["subprocess"] -> ["subprocess", "network"]',
            "warn",
        ),
        Finding("config-change", "module.svc.consumers", '[] -> ["app"]', "warn"),
    ]


def commit(root: Path, files: Mapping[str, str], message: str) -> None:
    for rel, text in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", message)


def cochange_repo(git_repo: GitRepo, count: int = 25) -> Path:
    """Six commits touch svc/a.py and web/b.py together; the rest touch noise."""
    root = git_repo({})
    for index in range(count):
        files = {f"noise/n{index}.txt": "x\n"}
        if index < 6:
            files |= {"svc/a.py": f"{index}\n", "web/b.py": f"{index}\n"}
            files |= {"svc/gone.py": f"{index}\n"}
        commit(root, files, f"c{index}")
    return root


COCHANGE_ONLY = [s for s in REGISTRY if s.name in {"history", "cochange"}]


def test_cochange_only_with_full(git_repo: GitRepo) -> None:
    root = cochange_repo(git_repo)
    git(root, "rm", "-q", "svc/gone.py")
    git(root, "commit", "-q", "-m", "drop gone")
    cfg = make_cfg(module("svc", owns=CHARTER), module("web", owns=CHARTER))
    assert {s.name: s.cost for s in REGISTRY}["cochange"] == "full"
    fast = measure(root, cfg, registry=COCHANGE_ONLY)
    assert COCHANGE_SECTION not in fast.counts
    assert "cochange" not in fast.sections_by_source
    full = measure(root, cfg, full=True, registry=COCHANGE_ONLY)
    # svc/gone.py <> web/b.py also co-changed, but the file is deleted now.
    assert full.counts[COCHANGE_SECTION] == {"svc/a.py <> web/b.py": 1}
    assert full.sections_by_source["cochange"] == [COCHANGE_SECTION]
    found = compare(full, Baseline(sections={COCHANGE_SECTION: {}}), cfg)
    found = [f for f in found if f.kind != "module-budget"]
    assert kinds(found) == [
        (COCHANGE_SECTION, "svc/a.py <> web/b.py", "warn"),
        ("wide-folder", "noise", "warn"),
    ]
    assert "6 shared commits" in found[0].detail


def test_short_history_skips_cochange_with_an_info_note(git_repo: GitRepo) -> None:
    root = cochange_repo(git_repo, count=8)
    cfg = make_cfg(module("svc", owns=CHARTER), module("web", owns=CHARTER))
    m = measure(root, cfg, full=True, registry=COCHANGE_ONLY)
    assert "cochange" not in m.unavailable
    assert COCHANGE_SECTION not in m.counts
    assert m.sections_by_source["cochange"] == []
    assert "co-change skipped" in str(m.extra[COCHANGE_NOTE_KEY])
    stored = make_b({COCHANGE_SECTION: {"svc/a.py <> web/b.py": 1}})
    assert improve(stored, m).sections == stored.sections
    found = compare(m, Baseline(sections={}), cfg)
    assert [f for f in found if f.kind != "module-budget"] == []


def test_scope_needs_astgrep(
    git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = git_repo({"svc/a.py": "import requests\n"})
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", "/nonexistent/ast-grep")
    cfg = make_cfg(module("svc", owns=CHARTER))
    chosen = [s for s in REGISTRY if s.name in {"astgrep", "scope", "graph"}]
    counts, _extra, unavailable, _, _ = run_sources(
        root, cfg, False, 20.0, registry=chosen
    )
    assert unavailable["scope"] == "needs astgrep"
    assert "module-capability" not in counts


def test_astgrep_scans_source_and_tests_minus_generated_and_vendor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[str]] = []

    def fake(
        _root: Path, paths: Sequence[str], config: Path, *, timeout: float
    ) -> list[Match]:
        seen.append(list(paths))
        assert config.name == "sgconfig.yml"
        assert config.is_file()
        assert timeout == 72
        return [imports("svc/a.py", "requests")]

    monkeypatch.setattr(code_sources, "run_astgrep", fake)
    shared = SharedInputs(
        files=["svc/a.py", "svc/gen_b.py", "vendor/v.py"], test_files=["tests/t.py"]
    )
    astgrep = next(s for s in REGISTRY if s.name == "astgrep")
    result = run_sources(
        tmp_path, make_cfg(), False, 90, shared=shared, registry=[astgrep]
    )
    assert seen == [["svc/a.py"], ["tests/t.py"]]
    assert shared.matches == [
        imports("svc/a.py", "requests"),
        imports("svc/a.py", "requests"),
    ]
    assert result.unavailable == {}
    assert result.counts == {}


def test_registry_scope_sources() -> None:
    by_name = {s.name: s for s in REGISTRY}
    assert (by_name["astgrep"].cost, by_name["astgrep"].sections) == ("fast", ())
    assert by_name["scope"].cost == "fast"
    assert by_name["scope"].sections == SCOPE_SECTIONS
    assert set(by_name["scope"].requires) == {"astgrep", "graph"}
    assert by_name["cochange"].sections == (COCHANGE_SECTION,)


def test_detected_charters_drop_unknown_consumers() -> None:
    counts = {
        "module-capability": {"svc::network": 1, "svc::subprocess": 1},
        "module-consumer": {"svc::web": 1, "svc::ghost": 1, "web::svc": 1},
    }
    charters, dropped = detected_charters(counts, ["svc", "web", "tests"])
    assert charters["svc"].capabilities == ("network", "subprocess")
    assert charters["svc"].consumers == ("web",)
    assert charters["web"].consumers == ("svc",)
    assert "tests" not in charters
    assert dropped == ["svc::ghost"]


def test_init_writes_detected_charter_with_empty_owns(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = git_repo(
        {
            "svc/a.py": "import requests\n",
            "web/v.py": "from svc import a\n",
            "tests/test_a.py": "x = 1\n",
        }
    )
    monkeypatch.setattr(code_sources, "run_lizard", lambda *_a: [])
    monkeypatch.setattr(code_sources, "run_jscpd", lambda *_a: {})
    monkeypatch.setattr(
        code_sources,
        "python_file_edges",
        lambda *_a, **_k: [FileEdge("web/v.py", "svc/a.py")],
    )
    monkeypatch.setattr(
        code_sources,
        "run_astgrep",
        lambda *_a, **_kw: [imports("svc/a.py", "requests")],
    )
    assert main(["init", "--root", str(root)]) == 0
    capsys.readouterr()
    cfg = load_config(root)
    by_name = {m.name: m for m in cfg.modules}
    assert by_name["svc"].owns == ""
    assert by_name["svc"].capabilities == ("network",)
    assert by_name["svc"].consumers == ("web",)
    assert by_name["web"].owns == ""
    assert by_name["web"].capabilities == ()
    for name in ("tests", "unassigned"):
        assert by_name[name].owns is None
        assert by_name[name].capabilities is None
    base = load_baseline(root)
    assert base.sections["module-capability"] == {}
    assert base.sections["module-consumer"] == {}
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "growth")
    assert main(["check", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "module-capability" not in out
    assert "module-consumer" not in out
    assert "WARN no-charter svc" in out
    assert "WARN no-charter web" in out
    assert "no-charter tests" not in out


def test_measure_passes_the_baseline_to_sources(tmp_path: Path) -> None:
    seen: list[Baseline | None] = []

    def run(_root: Path, _cfg: Config, shared: SharedInputs) -> SourceResult:
        seen.append(shared.baseline)
        return SourceResult(counts={}, extra={})

    probe = Source("probe", "fast", run)
    b = make_b({"module-cluster": {"svc::clusters": 1}})
    git(tmp_path, "init", "-q")
    measure(tmp_path, make_cfg(), registry=[probe], baseline=b)
    measure(tmp_path, make_cfg(), registry=[probe])
    assert seen == [b, None]


def test_follow_moves_never_carries_module_ids() -> None:
    b = make_b(
        {
            "module-capability": {"svc::network": 1},
            COCHANGE_SECTION: {"svc/a.py <> web/b.py": 1},
        }
    )
    cfg = make_cfg(module("svc", owns=CHARTER), module("web", owns=CHARTER))
    m = scope_m(cfg, files=["web/v.py"], matches=[imports("web/v.py", "requests")])
    m = replace(
        m,
        counts={**m.counts, COCHANGE_SECTION: {}},
        sections_by_source={**m.sections_by_source, "cochange": [COCHANGE_SECTION]},
    )
    moved = follow_moves(b, m, {"svc": "web", "svc/a.py": "svc/z.py"})
    assert moved.sections["module-capability"] == {"svc::network": Entry(1)}
    assert moved.sections[COCHANGE_SECTION] == {"svc/z.py <> web/b.py": Entry(1)}
    found = kinds(compare(m, moved, cfg))
    assert ("module-capability", "web::network", "fail") in found


def test_each_signal_kind_scores_once_per_module() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER), module("web", owns=CHARTER))
    m = scope_m(
        cfg,
        files=["svc/a.py"],
        matches=[imports("svc/a.py", "requests"), imports("svc/a.py", "subprocess")],
    )
    assert set(m.counts["module-capability"]) == {"svc::network", "svc::subprocess"}
    assert [f.kind for f in compare(m, EMPTY_SCOPE, cfg)] == [
        "module-capability",
        "module-capability",
    ]


def test_single_cluster_of_three_is_healthy() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER))
    files = [f"svc/{n}.py" for n in "abc"]
    edges = [FileEdge("svc/a.py", "svc/b.py"), FileEdge("svc/b.py", "svc/c.py")]
    m = scope_m(cfg, files=files, edges=edges)
    assert m.counts["module-cluster"] == {"svc::clusters": 0}
    assert compare(m, EMPTY_SCOPE, cfg) == []


def test_seeding_keeps_existing_cochange_entries_of_a_new_module() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER), module("web", owns=CHARTER))
    pair = "svc/a.py <> web/b.py"
    m = Measurement(
        module_lines={},
        counts={
            "module-cluster": {"svc::clusters": 0, "web::clusters": 0},
            COCHANGE_SECTION: {pair: 1},
        },
        extra={},
        large_files={},
        unavailable={},
        sections_by_source={
            "scope": ["module-cluster"],
            "cochange": [COCHANGE_SECTION],
        },
    )
    b = Baseline(
        sections={
            "module-cluster": {"svc::clusters": Entry(0)},
            COCHANGE_SECTION: {pair: Entry(1, reason="shared fixture")},
        }
    )
    seeded, _found = seed_baseline(b, m, cfg)
    assert seeded.sections[COCHANGE_SECTION][pair].reason == "shared fixture"


def graph_m(edges: dict[str, int], *, graph_ran: bool = True) -> Measurement:
    return Measurement(
        module_lines={},
        counts={"edges": edges} if graph_ran else {},
        extra={},
        large_files={},
        unavailable={} if graph_ran else {"graph": "timeout"},
        sections_by_source={"graph": ["edges"]},
    )


def test_old_graph_rule_reseeds_edges_keeping_reasons() -> None:
    b = Baseline(
        sections={
            "edges": {
                "a -> b : b/x.py": Entry(1, reason="kept on purpose", accepted="d"),
                "a -> b : b/gone.py": Entry(1),
            }
        }
    )
    m = graph_m({"a -> b : b/x.py": 1, "a -> c : c/y.py": 1})
    seeded, found = seed_baseline(b, m, make_cfg())
    assert seeded.graph_rule == GRAPH_RULE
    assert seeded.sections["edges"] == {
        "a -> b : b/x.py": Entry(1, reason="kept on purpose", accepted="d"),
        "a -> c : c/y.py": Entry(1),
    }
    assert [(f.kind, f.identity) for f in found] == [("baseline", "graph")]
    assert b.graph_rule == 0
    again, found = seed_baseline(seeded, m, make_cfg())
    assert found == []
    assert again.sections == seeded.sections


def test_old_graph_rule_waits_while_the_graph_is_not_judged() -> None:
    b = Baseline(sections={"edges": {"a -> b : b/x.py": Entry(1)}})
    seeded, found = seed_baseline(b, graph_m({}, graph_ran=False), make_cfg())
    assert seeded.graph_rule == 0
    assert seeded.sections == b.sections
    assert found == []


def test_fresh_baseline_takes_the_current_graph_rule_without_a_graph_warn() -> None:
    seeded, found = seed_baseline(Baseline(sections={}), graph_m({}), make_cfg())
    assert seeded.graph_rule == GRAPH_RULE
    assert [(f.kind, f.identity) for f in found] == [("baseline", "edges")]


def test_cochange_pairs_only_measured_source_files(git_repo: GitRepo) -> None:
    root = git_repo({})
    for index in range(25):
        files = {f"noise/n{index}.txt": "x\n"}
        if index < 6:
            files |= {
                "svc/a.py": f"{index}\n",
                "web/b.py": f"{index}\n",
                "CHANGELOG.md": f"{index}\n",
                "svc/gen_x.py": f"{index}\n",
            }
        commit(root, files, f"c{index}")
    cfg = replace(
        make_cfg(module("svc", owns=CHARTER), module("web", owns=CHARTER)),
        source=("**/*.py",),
    )
    m = measure(root, cfg, full=True, registry=COCHANGE_ONLY)
    assert m.counts[COCHANGE_SECTION] == {"svc/a.py <> web/b.py": 1}


def test_text_report_shows_cochange_note() -> None:
    m = Measurement(
        module_lines={},
        counts={},
        extra={COCHANGE_NOTE_KEY: COCHANGE_SKIPPED},
        large_files={},
        unavailable={},
        sections_by_source={"cochange": []},
    )
    text = render_text([], "observe", info_notes(m))
    assert f"INFO {COCHANGE_SKIPPED}" in text.splitlines()


def test_text_report_shows_package_clash_notes() -> None:
    note = "Python package tests is under several import roots (a, b); ..."
    m = Measurement(
        module_lines={},
        counts={},
        extra={GRAPH_NOTES: [note, 3]},
        large_files={},
        unavailable={},
        sections_by_source={"graph": []},
    )
    assert info_notes(m) == [note]
    assert f"INFO {note}" in render_text([], "observe", info_notes(m)).splitlines()


def scoped_repo(git_repo: GitRepo, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repo with svc and web; tools replaced so nothing external runs."""
    root = git_repo(
        {
            "svc/a.py": "import requests\n",
            "web/v.py": "from svc import a\n",
            "AGENTS.md": "# a\n",
        }
    )
    monkeypatch.setattr(code_sources, "run_lizard", lambda *_a: [])
    monkeypatch.setattr(code_sources, "run_jscpd", lambda *_a: {})
    monkeypatch.setattr(
        code_sources,
        "python_file_edges",
        lambda *_a, **_k: [FileEdge("web/v.py", "svc/a.py")],
    )
    monkeypatch.setattr(
        code_sources,
        "run_astgrep",
        lambda *_a, **_kw: [imports("svc/a.py", "requests")],
    )
    return root


def run_cli(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    code = main(list(argv))
    return code, capsys.readouterr().out


def test_plan_one_baseline_is_seeded_once(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = scoped_repo(git_repo, monkeypatch)
    assert run_cli(capsys, "init", "--root", str(root))[0] == 0
    base = load_baseline(root)
    old = Baseline(
        sections={s: ids for s, ids in base.sections.items() if s not in SCOPE_SECTIONS}
    )
    save_baseline(root, old)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "plan 1 baseline")
    _, out = run_cli(capsys, "check", "--update", "--all-warnings", "--root", str(root))
    seeded = [line for line in out.splitlines() if "seeded section" in line]
    assert sorted(seeded) == sorted(
        f"WARN baseline {s}: seeded section {s} "
        f"({len(load_baseline(root).sections[s])} entries)"
        for s in SCOPE_SECTIONS
    )
    assert "module-cluster svc" not in out
    assert "refactor-due" not in out
    _, out = run_cli(capsys, "check", "--all-warnings", "--root", str(root))
    assert "seeded" not in out


def test_a_read_only_check_says_that_its_seed_was_not_saved(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = scoped_repo(git_repo, monkeypatch)
    assert run_cli(capsys, "init", "--root", str(root))[0] == 0
    base = load_baseline(root)
    known = {s: ids for s, ids in base.sections.items() if s != "module-surface"}
    save_baseline(root, Baseline(sections=known))
    for _ in range(2):
        code, out = run_cli(capsys, "check", "--all-warnings", "--root", str(root))
        assert "WARN baseline module-surface: seeded section" in out
        assert "not saved: run update or check --update to record it" in out
        assert code == 0
    assert "module-surface" not in load_baseline(root).sections


def test_an_update_never_records_a_grown_design_count(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = scoped_repo(git_repo, monkeypatch)
    found = [export("svc/a.py")]
    monkeypatch.setattr(code_sources, "run_astgrep", lambda *_a, **_kw: found)
    assert run_cli(capsys, "init", "--root", str(root))[0] == 0
    before = load_baseline(root).sections["module-surface"]
    found += [export("svc/a.py", line) for line in range(2, 40)]
    assert run_cli(capsys, "update", "--root", str(root))[0] == 0
    assert load_baseline(root).sections["module-surface"] == before
    _, out = run_cli(capsys, "check", "--all-warnings", "--root", str(root))
    assert "WARN module-surface svc::export" in out


def add_module(root: Path, name: str) -> None:
    path = root / "agent-practice-sprawl.toml"
    path.write_text(
        path.read_text(encoding="utf-8")
        + f'\n[[module]]\nname = "{name}"\npaths = ["{name}/**"]\n'
        'budget_lines = 900\nreason = "r"\nowns = "Fetch prices"\n',
        encoding="utf-8",
    )


def test_new_module_is_seeded_not_refactor_due(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = scoped_repo(git_repo, monkeypatch)
    assert run_cli(capsys, "init", "--root", str(root))[0] == 0
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "growth")
    for n in "abcde":
        (root / "prices").mkdir(exist_ok=True)
        (root / "prices" / f"{n}.py").write_text("x = 1\n", encoding="utf-8")
    add_module(root, "prices")
    found = [
        imports("svc/a.py", "requests"),
        imports("prices/a.py", "requests"),
        imports("prices/b.py", "subprocess"),
        export("prices/c.py"),
    ]
    monkeypatch.setattr(code_sources, "run_astgrep", lambda *_a, **_kw: found)
    _, out = run_cli(capsys, "check", "--update", "--all-warnings", "--root", str(root))
    assert "WARN scope prices: seeded new module prices" in out
    assert "refactor-due prices" not in out
    assert "module-capability prices" not in out
    assert "module-surface prices" not in out
    found.append(imports("prices/d.py", "sqlite3"))
    _, out = run_cli(capsys, "check", "--all-warnings", "--root", str(root))
    assert "seeded new module" not in out
    assert "FAIL module-capability prices::database" in out


def test_init_does_not_block_on_a_full_source(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = scoped_repo(git_repo, monkeypatch)

    def broken(_root: Path, _cfg: Config, _shared: SharedInputs) -> ToolResult:
        return ToolResult(ok=False, stdout="", error="timeout")

    registry = [s for s in REGISTRY if s.name != "cochange"]
    full = Source("cochange", "full", broken, (COCHANGE_SECTION,))
    monkeypatch.setattr(measure_module, "REGISTRY", [*registry, full])
    code, out = run_cli(capsys, "init", "--root", str(root))
    assert code == 0
    assert "cochange (timeout)" in out
    assert COCHANGE_SECTION not in load_baseline(root).sections


def test_scope_counts_leave_empty_init_out_of_cluster_ratio(tmp_path: Path) -> None:
    cfg = make_cfg(module("svc"))
    (tmp_path / "svc").mkdir()
    (tmp_path / "svc" / "__init__.py").write_text("")
    files = ["svc/__init__.py", *(f"svc/m{i}.py" for i in range(5))]
    inputs = ScopeInputs(files, [], [], CAPS, EMPTY_SCOPE, root=tmp_path)
    _counts, extra = scope_counts(cfg, inputs)
    reasons = extra[CLUSTER_RATIO_REASON_KEY]
    assert isinstance(reasons, dict)
    assert reasons["svc"] == "5 clusters over 5 files (ratio 1.00)"
    _counts, extra = scope_counts(cfg, replace(inputs, root=None))
    reasons = extra[CLUSTER_RATIO_REASON_KEY]
    assert isinstance(reasons, dict)
    assert reasons["svc"] == "6 clusters over 6 files (ratio 1.00)"


def test_linked_prefix_groups_warn_without_scoring() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER), mode="enforce")
    prefixes = ("art", "load", "save")
    files = [f"svc/{prefix}_{n}.py" for prefix in prefixes for n in range(10)]
    first, second, third = (f"svc/{prefix}_0.py" for prefix in prefixes)
    m = scope_m(
        cfg,
        files=files,
        edges=[
            FileEdge(first, second),
            FileEdge(second, third),
            FileEdge(third, first),
        ],
    )
    assert m.counts["module-prefixes"] == {}
    found = compare(m, EMPTY_SCOPE, cfg)
    assert kinds([f for f in found if f.kind == "linked-prefix-group"]) == [
        ("linked-prefix-group", f"svc::svc/{prefix}", "warn") for prefix in prefixes
    ]
    plain = replace(
        m, extra={k: v for k, v in m.extra.items() if k != LINKED_PREFIX_KEY}
    )
    assert [f for f in found if f.kind != "linked-prefix-group"] == compare(
        plain, EMPTY_SCOPE, cfg
    )


def test_cross_folder_linked_prefix_groups_warn_without_scoring() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER), mode="enforce")
    files = [
        f"svc/{folder}/{prefix}_{n}.py"
        for folder, prefix in (("one", "art"), ("two", "load"))
        for n in range(3)
    ]
    m = scope_m(
        cfg, files=files, edges=[FileEdge("svc/one/art_0.py", "svc/two/load_0.py")]
    )
    assert m.counts["module-prefixes"] == {}
    assert kinds(
        [f for f in compare(m, EMPTY_SCOPE, cfg) if f.kind == "linked-prefix-group"]
    ) == [
        ("linked-prefix-group", "svc::svc/one/art", "warn"),
        ("linked-prefix-group", "svc::svc/two/load", "warn"),
    ]
