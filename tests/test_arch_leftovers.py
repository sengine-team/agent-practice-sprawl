"""v2 pairs, and shims or re-export modules (plan 3b, Task 1)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl import cli
from agent_practice_sprawl.baseline import (
    Baseline,
    BaselineError,
    Entry,
    Seen,
    baseline_text,
    parse_baseline,
    save_baseline,
)
from agent_practice_sprawl.checks import code_sources
from agent_practice_sprawl.checks.details import section_severity
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.commands.config_history import config_changes
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.inspect.architecture import (
    DEAD_SHIM,
    PAIR_CALLERS_KEY,
    SHIM,
    TREE_SITTER_ENV,
    VERSION_PAIR,
    Definition,
    definitions,
    parse_tags,
)
from agent_practice_sprawl.inspect.leftovers import (
    ArchInputs,
    leftover_counts,
    shim_counts,
)
from agent_practice_sprawl.inspect.shim_modules import Shim, shims
from agent_practice_sprawl.inspect.version_pairs import (
    VersionPair,
    live_pairs,
    pair_counts,
    strip_markers,
    version_pairs,
)
from agent_practice_sprawl.ratchet.carry import follow_moves
from agent_practice_sprawl.ratchet.seeding import record_first_seen
from agent_practice_sprawl.ratchet.update import improve
from agent_practice_sprawl.readers.astgrep import ASTGREP_ENV, SGCONFIG, run_astgrep
from agent_practice_sprawl.readers.depcruise_graph import ts_read_files
from agent_practice_sprawl.readers.duplication import run_jscpd
from agent_practice_sprawl.readers.graph import FileEdge
from agent_practice_sprawl.readers.matches import Match
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.records import Measurement, SourceResult
from agent_practice_sprawl.sidecar import ConfigError
from conftest import FAKE_TOOL

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

TODAY = date(2026, 11, 23)
FIXTURES = Path(__file__).parent / "fixtures"
ARCH_SOURCE = {"architecture": [VERSION_PAIR, DEAD_SHIM, SHIM]}
STORE = "pkg/store.py::<module>"
STORE_V2 = "pkg/store_v2.py::<module>"

ast_grep_needed = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


def make_cfg(severity: Mapping[str, str] | None = None) -> Config:
    text = "".join(
        f'[sections.{name}]\nseverity = "{value}"\n'
        for name, value in (severity or {}).items()
    )
    return parse_config(text)


def make_m(
    counts: Mapping[str, dict[str, int]], extra: dict[str, object] | None = None
) -> Measurement:
    return Measurement(
        module_lines={},
        counts=dict(counts),
        extra=extra or {},
        large_files={},
        unavailable={},
        sections_by_source=dict(ARCH_SOURCE),
    )


def edge(importer: str, imported: str) -> FileEdge:
    return FileEdge(importer=importer, imported=imported)


def match(rule: str, path: str, line: int) -> Match:
    return Match(rule=rule, path=path, line=line, captures={})


def reexport_module(path: str, count: int, *, first: int = 1) -> list[Match]:
    """``count`` module-level re-exports, each also a statement."""
    found: list[Match] = []
    for line in range(first, first + count):
        found.append(match("arch-reexport-python", path, line))
        found.append(match("arch-statement-python", path, line))
    return found


# --- v2 pairs -------------------------------------------------------------------


def test_store_v2_and_store_both_called_is_pair() -> None:
    files = ["pkg/store.py", "pkg/store_v2.py", "pkg/app.py", "pkg/cli.py"]
    pairs = version_pairs([], files)
    assert pairs == [(STORE, STORE_V2)]
    edges = [
        edge("pkg/app.py", "pkg/store.py"),
        edge("pkg/cli.py", "pkg/store.py"),
        edge("pkg/cli.py", "pkg/store_v2.py"),
    ]
    assert live_pairs(pairs, edges) == [VersionPair(STORE, STORE_V2, 2, 1)]


def test_pair_called_only_from_tests_is_not_live() -> None:
    pairs = version_pairs([], ["pkg/store.py", "pkg/store_v2.py"])
    edges = [
        edge("pkg/app.py", "pkg/store.py"),
        edge("tests/test_store.py", "pkg/store_v2.py"),
    ]
    assert live_pairs(pairs, edges, tests={"tests/test_store.py"}) == []


def test_definition_pair_counts_callers_that_name_it() -> None:
    defs = [
        Definition("r", "pkg/io.py", "load", "function", 1),
        Definition("r", "pkg/io.py", "load_v2", "function", 9),
    ]
    pairs = version_pairs(defs, ["pkg/io.py", "pkg/app.py"])
    assert pairs == [("pkg/io.py::load", "pkg/io.py::load_v2")]
    edges = [edge("pkg/app.py", "pkg/io.py")]
    only_new = {"load": {"pkg/io.py": 1}, "load_v2": {"pkg/app.py": 2}}
    assert live_pairs(pairs, edges, mentions=only_new) == []
    both = {"load": {"pkg/io.py": 2}, "load_v2": {"pkg/app.py": 1}}
    assert live_pairs(pairs, edges, mentions=both) == [
        VersionPair("pkg/io.py::load", "pkg/io.py::load_v2", 1, 1)
    ]


@pytest.mark.parametrize(
    ("name", "stripped", "rank", "strength"),
    [
        ("store_v2", "store", 2, "strong"),
        ("store_v3_client", "store_client", 3, "strong"),
        ("new_store", "store", 1000, "strong"),
        ("old_store", "store", 0, "strong"),
        ("legacy_store", "store", 0, "strong"),
        ("store_compat", "store", 0, "strong"),
        ("store_legacy", "store", 0, "strong"),
        ("store_old", "store", 0, "strong"),
        ("store_new", "store", 1000, "strong"),
        ("StoreV2", "Store", 2, "strong"),
        ("storeV2", "store", 2, "strong"),
        ("NewStore", "Store", 1000, "strong"),
        ("newStore", "store", 1000, "strong"),
        ("LegacyClient", "Client", 0, "strong"),
        ("ClientCompat", "Client", 0, "strong"),
        ("ClientOld", "Client", 0, "strong"),
        ("store2", "store", 2, "weak"),
        ("log2", "log2", 1, ""),
        ("atan2", "atan2", 1, ""),
        ("Vec2", "Vec2", 1, ""),
        ("utf2", "utf2", 1, ""),
        ("store", "store", 1, ""),
        ("threshold_older", "threshold_older", 1, ""),
        ("make_newer", "make_newer", 1, ""),
        ("makeNewer", "makeNewer", 1, ""),
        ("newline", "newline", 1, ""),
    ],
)
def test_strip_markers(name: str, stripped: str, rank: int, strength: str) -> None:
    assert strip_markers(name) == (stripped, rank, strength)


def d(path: str, name: str) -> Definition:
    return Definition("r", path, name, "function", 1)


def test_strong_marker_pairs_across_files_in_one_folder() -> None:
    defs = [d("pkg/a.py", "fetch"), d("pkg/b.py", "fetch_v2")]
    assert version_pairs(defs, ["pkg/a.py", "pkg/b.py"]) == [
        ("pkg/a.py::fetch", "pkg/b.py::fetch_v2")
    ]
    other_folder = [d("pkg/a.py", "fetch"), d("web/b.py", "fetch_v2")]
    assert version_pairs(other_folder, []) == []


def test_camel_case_pairs() -> None:
    defs = [
        d("web/store.ts", "Store"),
        d("web/store_next.ts", "StoreV2"),
        d("web/api.ts", "LegacyClient"),
        d("web/api.ts", "Client"),
    ]
    assert version_pairs(defs, []) == [
        ("web/api.ts::LegacyClient", "web/api.ts::Client"),
        ("web/store.ts::Store", "web/store_next.ts::StoreV2"),
    ]


def test_trailing_two_pairs_only_within_one_file() -> None:
    same = [d("pkg/a.py", "parse"), d("pkg/a.py", "parse2")]
    assert version_pairs(same, []) == [("pkg/a.py::parse", "pkg/a.py::parse2")]
    apart = [d("pkg/a.py", "parse"), d("pkg/b.py", "parse2")]
    assert version_pairs(apart, []) == []
    known = [d("pkg/a.py", "log"), d("pkg/a.py", "log2")]
    assert version_pairs(known, []) == []
    files = ["pkg/store.py", "pkg/store2.py"]
    assert version_pairs([], files) == []


def test_private_names_never_pair() -> None:
    defs = [d("pkg/config.py", "_modules"), d("pkg/seeding.py", "_new_modules")]
    assert version_pairs(defs, ["pkg/config.py", "pkg/seeding.py"]) == []


def test_plain_duplicates_never_pair() -> None:
    defs = [
        Definition("r", "pkg/a.py", "run", "function", 1),
        Definition("r", "pkg/b.py", "run", "function", 1),
    ]
    assert version_pairs(defs, ["pkg/a.py", "pkg/b.py"]) == []


def test_pairs_need_the_same_folder_and_suffix() -> None:
    files = ["a/store.py", "b/store_v2.py", "a/store_v2.ts"]
    assert version_pairs([], files) == []


def test_old_side_callers_rising_warns() -> None:
    pair = VersionPair(STORE, STORE_V2, old_callers=3, new_callers=1)
    seen = {STORE: Seen("2026-11-20", 2)}
    counts = pair_counts([pair], seen, TODAY)
    assert counts == {STORE: 3}
    m = make_m({VERSION_PAIR: counts}, {"arch-version-pair-new": {STORE: STORE_V2}})
    findings = compare(m, Baseline(sections={VERSION_PAIR: {}}), make_cfg())
    assert [(f.kind, f.identity, f.severity) for f in findings] == [
        (VERSION_PAIR, STORE, "warn")
    ]
    assert STORE_V2 in findings[0].detail


def test_young_pair_is_not_judged_until_30_days() -> None:
    pair = VersionPair(STORE, STORE_V2, old_callers=2, new_callers=1)
    assert pair_counts([pair], {}, TODAY) == {}
    assert pair_counts([pair], {STORE: Seen("2026-10-24", 2)}, TODAY) == {}
    assert pair_counts([pair], {STORE: Seen("2026-10-23", 2)}, TODAY) == {STORE: 2}


def test_first_seen_is_recorded_and_keeps_its_date() -> None:
    m = make_m({VERSION_PAIR: {}}, {PAIR_CALLERS_KEY: {STORE: 2}})
    first = record_first_seen(Baseline(sections={}), m, TODAY)
    assert first.first_seen == {VERSION_PAIR: {STORE: Seen("2026-11-23", 2)}}
    later = make_m({VERSION_PAIR: {}}, {PAIR_CALLERS_KEY: {STORE: 1}})
    again = record_first_seen(first, later, date(2026, 12, 1))
    assert again.first_seen == {VERSION_PAIR: {STORE: Seen("2026-11-23", 1)}}
    gone = record_first_seen(
        again, make_m({VERSION_PAIR: {}}, {PAIR_CALLERS_KEY: {}}), TODAY
    )
    assert gone.first_seen == {VERSION_PAIR: {}}


def test_first_seen_is_kept_while_the_section_is_not_judged() -> None:
    b = Baseline(sections={}, first_seen={VERSION_PAIR: {STORE: Seen("2026-01-01", 1)}})
    unjudged = Measurement({}, {}, {}, {}, {"architecture": "timeout"}, ARCH_SOURCE)
    assert record_first_seen(b, unjudged, TODAY) is b


def test_first_seen_survives_json_improve_and_moves() -> None:
    b = Baseline(
        sections={VERSION_PAIR: {STORE: Entry(2)}},
        first_seen={VERSION_PAIR: {STORE: Seen("2026-10-01", 2)}},
    )
    assert parse_baseline(baseline_text(b)) == b
    assert '"first_seen"' not in baseline_text(Baseline(sections={}))
    m = make_m({VERSION_PAIR: {STORE: 1}})
    assert improve(b, m).first_seen == b.first_seen
    moved = follow_moves(b, m, {"pkg/store.py": "pkg/storage.py"})
    assert moved.first_seen == {
        VERSION_PAIR: {"pkg/storage.py::<module>": Seen("2026-10-01", 2)}
    }


def test_first_seen_date_must_be_iso() -> None:
    text = baseline_text(
        Baseline(sections={}, first_seen={VERSION_PAIR: {STORE: Seen("2026-10-01", 2)}})
    )
    for bad in ("20261001", "2026-13-01", "Oct 1", "2026-10-01T00:00"):
        with pytest.raises(BaselineError, match="YYYY-MM-DD"):
            parse_baseline(text.replace("2026-10-01", bad))


def test_first_seen_edits_are_config_changes(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": ""})
    other = "pkg/io.py::load"
    save_baseline(
        root,
        Baseline(
            sections={},
            first_seen={
                VERSION_PAIR: {
                    STORE: Seen("2026-10-01", 2),
                    other: Seen("2026-10-01", 2),
                    "pkg/a.py::f": Seen("2026-10-01", 2),
                }
            },
        ),
    )
    git_add_commit(root)
    save_baseline(
        root,
        Baseline(
            sections={},
            first_seen={
                VERSION_PAIR: {
                    STORE: Seen("2026-11-20", 2),
                    other: Seen("2026-10-01", 3),
                    "pkg/b.py::f": Seen("2026-11-23", 1),
                }
            },
        ),
    )
    where = f"first_seen:{VERSION_PAIR}/"
    assert config_changes(root) == [
        Finding("config-change", f"{where}pkg/a.py::f", "2026-10-01/2 -> none", "warn"),
        Finding(
            "config-change", f"{where}{other}", "2026-10-01/2 -> 2026-10-01/3", "warn"
        ),
        Finding(
            "config-change", f"{where}{STORE}", "2026-10-01/2 -> 2026-11-20/2", "warn"
        ),
    ]
    save_baseline(
        root,
        Baseline(
            sections={},
            first_seen={
                VERSION_PAIR: {
                    STORE: Seen("2026-09-01", 1),
                    other: Seen("2026-10-01", 2),
                    "pkg/a.py::f": Seen("2026-10-01", 2),
                }
            },
        ),
    )
    assert config_changes(root) == []


def git_add_commit(root: Path) -> None:
    for args in (["add", "-A"], ["commit", "-q", "-m", "baseline"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def test_one_dead_shim_gone_does_not_hide_a_new_one() -> None:
    """Arch names repeat (``<module>``), so they are never carried by name."""
    b = Baseline(sections={DEAD_SHIM: {"pkg/a_compat.py::<module>": Entry(1)}})
    m = make_m({DEAD_SHIM: {"pkg/b_compat.py::<module>": 1}, SHIM: {}})
    moved = follow_moves(b, m, {})
    assert moved.sections[DEAD_SHIM] == {"pkg/a_compat.py::<module>": Entry(1)}
    findings = compare(m, moved, make_cfg())
    assert [(f.kind, f.identity, f.severity) for f in findings] == [
        (DEAD_SHIM, "pkg/b_compat.py::<module>", "fail")
    ]
    renamed = follow_moves(b, m, {"pkg/a_compat.py": "pkg/b_compat.py"})
    assert compare(m, renamed, make_cfg()) == []


def test_renamed_pair_escapes_markers() -> None:
    """``store_next`` is outside the marker list; the clone check catches it."""
    assert version_pairs([], ["pkg/store.py", "pkg/store_next.py"]) == []


STORE_CODE = """def open_store(path, mode):
    handle = {"path": path, "mode": mode, "rows": []}
    for line in range(10):
        handle["rows"].append(line * 2)
    if mode == "read":
        handle["ready"] = True
    else:
        handle["ready"] = False
    total = sum(handle["rows"])
    handle["total"] = total
    return handle
"""


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("npx") is None, reason="npx is not on PATH")
def test_renamed_pair_is_caught_as_clone(tmp_path: Path) -> None:
    for name in ("store.py", "store_next.py"):
        target = tmp_path / "pkg" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(STORE_CODE, encoding="utf-8")
    files = ["pkg/store.py", "pkg/store_next.py"]
    assert version_pairs([], files) == []
    clones = run_jscpd(tmp_path, files, 8)
    assert not isinstance(clones, ToolResult), clones.error
    assert "pkg/store.py <> pkg/store_next.py" in clones


# --- shims --------------------------------------------------------------------


def imported(path: str, line: int, names: str) -> Match:
    """A Python ``from X import <names>`` statement."""
    return Match("arch-import-python", path, line, {"NAMES": names, "M": "x"})


def statements(path: str, lines: range) -> list[Match]:
    return [match("arch-statement-python", path, line) for line in lines]


def test_module_with_many_imports_and_one_function_is_not_shim() -> None:
    path = "pkg/worker.py"
    matches = [
        *(imported(path, line, f"name{line}") for line in range(1, 10)),
        *statements(path, range(1, 11)),
        match("arch-definition-python", path, 10),
    ]
    assert shims(matches, [], [path]) == []


def test_imports_count_as_reexports_when_exported_or_self_aliased() -> None:
    path = "pkg/facade.py"
    base = [*statements(path, range(1, 11)), match("arch-definition-python", path, 10)]
    star = [*base, *(imported(path, line, "*") for line in range(1, 10))]
    aliased = [
        *base,
        *(imported(path, line, f"a{line} as a{line}") for line in range(1, 10)),
    ]
    listed = [
        *base,
        *(imported(path, line, f"a{line},b{line} as c{line}") for line in range(1, 10)),
        *(Match("surface-export-python", path, 11, {"NAME": n}) for n in ("a1", "c1")),
        *(
            Match("surface-export-python", path, 11, {"NAME": f"{n}{i}"})
            for i in range(2, 10)
            for n in ("a", "c")
        ),
    ]
    for found in (star, aliased, listed):
        assert shims(found, [], [path]) == [Shim(path, 0)]


def test_module_level_deprecation_warning_is_a_marker_anywhere() -> None:
    path = "pkg/old_api.py"
    matches = [
        *statements(path, range(1, 40)),
        match("arch-definition-python", path, 5),
        match("arch-deprecation-python", path, 38),
    ]
    assert shims(matches, [], [path]) == [Shim(path, 0)]


def test_typescript_without_tsconfig_is_not_graphed(tmp_path: Path) -> None:
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "tsconfig.json").write_text("{}", encoding="utf-8")
    paths = ["web/index.ts", "lone/barrel.ts", "lone/notes.md"]
    assert ts_read_files(tmp_path, paths) == {"web/index.ts"}
    barrel = [
        match("arch-reexport-ts", "lone/barrel.ts", 1),
        match("arch-statement-ts", "lone/barrel.ts", 1),
    ]
    graphed = ts_read_files(tmp_path, paths)
    found = shims(barrel, [], ["lone/barrel.ts"], graphed=graphed)
    assert shim_counts(found) == {DEAD_SHIM: {}, SHIM: {"lone/barrel.ts::<module>": 0}}


def test_graph_source_records_the_files_it_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "tsconfig.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(code_sources, "python_file_edges", lambda *_a, **_k: [])
    monkeypatch.setattr(code_sources, "ts_file_edges", lambda _root, _cfg: [])
    files = ["pkg/__init__.py", "pkg/a.py", "loose.py", "web/a.ts", "lone/b.ts"]
    shared = SharedInputs(files=files, test_files=[])
    assert isinstance(
        code_sources.graph_source(tmp_path, make_cfg(), shared), SourceResult
    )
    assert shared.graphed == {"pkg/__init__.py", "pkg/a.py", "web/a.ts"}


def test_package_init_reexport_not_shim() -> None:
    files = ["pkg/__init__.py", "pkg/compat/__init__.py", "web/index.ts", "pkg/app.py"]
    matches = [
        *reexport_module("pkg/__init__.py", 3),
        *reexport_module("pkg/compat/__init__.py", 3),
        match("arch-reexport-ts", "web/index.ts", 1),
        match("arch-statement-ts", "web/index.ts", 1),
    ]
    edges = [edge("pkg/app.py", "pkg/__init__.py")]
    assert shims(matches, edges, files) == [Shim("pkg/compat/__init__.py", 0)]


def test_package_init_with_marker_is_shim() -> None:
    matches = [
        match("arch-compat-marker-python", "pkg/__init__.py", 1),
        *reexport_module("pkg/__init__.py", 1, first=3),
        match("arch-statement-python", "pkg/__init__.py", 4),
    ]
    found = shims(
        matches,
        [edge("pkg/app.py", "pkg/__init__.py")],
        ["pkg/__init__.py", "pkg/app.py"],
    )
    assert found == [Shim("pkg/__init__.py", 1)]


def test_marker_below_the_first_statement_does_not_count() -> None:
    matches = [
        match("arch-statement-python", "pkg/big.py", 1),
        match("arch-statement-python", "pkg/big.py", 5),
        match("arch-compat-marker-python", "pkg/big.py", 9),
    ]
    assert shims(matches, [], ["pkg/big.py"]) == []


def test_mostly_real_code_is_not_shim() -> None:
    matches = [
        *reexport_module("pkg/mixed.py", 8),
        match("arch-statement-python", "pkg/mixed.py", 20),
        match("arch-statement-python", "pkg/mixed.py", 30),
    ]
    assert shims(matches, [], ["pkg/mixed.py"]) == []


def test_compat_module_with_no_importers_fails() -> None:
    files = ["pkg/old_store.py", "pkg/store.py"]
    matches = [
        match("arch-compat-marker-python", "pkg/old_store.py", 1),
        match("arch-reexport-python", "pkg/old_store.py", 3),
        match("arch-statement-python", "pkg/old_store.py", 3),
    ]
    edges = [
        edge("pkg/old_store.py", "pkg/store.py"),
        edge("tests/test_old.py", "pkg/old_store.py"),
    ]
    counts = shim_counts(shims(matches, edges, files))
    assert counts == {DEAD_SHIM: {"pkg/old_store.py::<module>": 1}, SHIM: {}}
    findings = compare(make_m(counts), Baseline(sections={}), make_cfg())
    assert [(f.kind, f.severity) for f in findings] == [(DEAD_SHIM, "fail")]


def test_shim_with_importers_warns_and_unknown_coverage_never_fails() -> None:
    files = ["pkg/old.py", "pkg/app.py", "native/old.rs"]
    matches = [*reexport_module("pkg/old.py", 2), *reexport_module("native/old.rs", 1)]
    found = shims(
        matches, [edge("pkg/app.py", "pkg/old.py")], files, graphed={"pkg/old.py"}
    )
    assert shim_counts(found) == {
        DEAD_SHIM: {},
        SHIM: {"native/old.rs::<module>": 0, "pkg/old.py::<module>": 1},
    }
    findings = compare(make_m(shim_counts(found)), Baseline(sections={}), make_cfg())
    assert {f.severity for f in findings} == {"warn"}


def test_dead_shim_severity_can_be_overridden() -> None:
    assert section_severity(DEAD_SHIM, make_cfg()) == "fail"
    assert section_severity(SHIM, make_cfg()) == "warn"
    assert section_severity(DEAD_SHIM, make_cfg({DEAD_SHIM: "warn"})) == "warn"


# --- the rules, run for real --------------------------------------------------

RULE_SAMPLE = {
    "pkg/worker.py": "".join(f"from pkg.m{i} import f{i}\n" for i in range(9))
    + "\n\ndef run():\n    return f0()\n",
    "pkg/old_api.py": (
        "import warnings\n\n\ndef call():\n    return 1\n\n\n"
        'warnings.warn("use pkg.store", DeprecationWarning, stacklevel=2)\n'
    ),
    "pkg/__init__.py": "from pkg.store import Store\n__all__ = ['Store']\n",
    "pkg/old_store.py": (
        "#!/usr/bin/env python\n"
        '"""Kept for compatibility: import pkg.store instead."""\n'
        "from __future__ import annotations\n"
        "\n"
        "from pkg.store import Store as Store, open_store\n"
        "from pkg.extra import *\n"
    ),
    "pkg/store.py": (
        "def open_store():\n"
        "    # deprecated inside a function: not a header marker\n"
        "    return 1\n"
        "\n"
        "class Store:\n"
        "    pass\n"
    ),
    "web/barrel.ts": "// backwards compat barrel\nexport * from './a';\nexport { b } from './b';\n",
    "web/index.ts": "export * from './a';\nexport { b } from './b';\n",
    "rs/old.rs": "//! Legacy shim for the old API.\npub use crate::store::Store;\n",
}


@ast_grep_needed
def test_rules_find_the_shims(tmp_path: Path) -> None:
    for rel, text in RULE_SAMPLE.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    files = sorted(RULE_SAMPLE)
    found = run_astgrep(tmp_path, files, SGCONFIG)
    assert not isinstance(found, ToolResult), found.error
    arch = [m for m in found if m.rule.startswith(("arch-", "surface-export-"))]
    assert [s.path for s in shims(arch, [], files)] == [
        "pkg/old_api.py",
        "pkg/old_store.py",
        "rs/old.rs",
        "web/barrel.ts",
    ]
    markers = {(m.path, m.line) for m in arch if "compat-marker" in m.rule}
    assert markers == {("pkg/old_store.py", 2), ("web/barrel.ts", 1), ("rs/old.rs", 1)}


@ast_grep_needed
def test_cpp_forwarding_header_is_a_shim(tmp_path: Path) -> None:
    files = {
        "inc/fwd.hpp": (
            "#pragma once\n"
            "#ifndef FWD_HPP\n"
            "#define FWD_HPP\n"
            '#include "a.hpp"\n'
            "#include <vector>\n"
            "#endif\n"
        ),
        "inc/mixed.hpp": '#pragma once\n#include "a.hpp"\nint declared();\n',
    }
    for rel, text in files.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    found = run_astgrep(tmp_path, sorted(files), SGCONFIG)
    assert not isinstance(found, ToolResult), found.error
    assert [s.path for s in shims(found, [], sorted(files))] == ["inc/fwd.hpp"]


# --- definitions --------------------------------------------------------------

CTAGS_LINES = (
    '{"_type": "ptag", "name": "JSON_OUTPUT_VERSION"}\n'
    '{"_type": "tag", "name": "Store", "path": "./pkg/store.py", "line": 5, "kind": "class"}\n'
    '{"_type": "tag", "name": "get", "path": "./pkg/store.py", "line": 6, "kind": "member", "language": "Python"}\n'
    '{"_type": "tag", "name": "x", "path": "./a.rs", "line": 2, "kind": "member", "language": "Rust"}\n'
    '{"_type": "tag", "name": "f", "path": "./a.sh", "line": 1, "kind": "function", "language": "Sh"}\n'
    '{"_type": "tag", "name": "open_store", "path": "./pkg/store.py", "line": 1, "kind": "function"}\n'
    '{"_type": "tag", "name": "LIMIT", "path": "./pkg/store.py", "line": 9, "kind": "variable"}\n'
)


def test_parse_tags_keeps_functions_methods_and_classes() -> None:
    assert parse_tags(CTAGS_LINES, "repo", Path("/r")) == [
        Definition("repo", "pkg/store.py", "Store", "class", 5),
        Definition("repo", "pkg/store.py", "get", "method", 6),
        Definition("repo", "pkg/store.py", "open_store", "function", 1),
    ]


def test_definitions_use_ctags_when_forced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "tags.json"
    out.write_text(CTAGS_LINES, encoding="utf-8")
    argv = tmp_path / "argv.json"
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_SYMBOLS", "ctags")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_CTAGS", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(out))
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    found = definitions(tmp_path, ["pkg/store.py"], "repo")
    assert not isinstance(found, ToolResult)
    assert [d.name for d in found] == ["Store", "get", "open_store"]
    assert "--map-TypeScript=+.tsx" in argv.read_text(encoding="utf-8")


def _ctags_script(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8", newline="\n")
    path.chmod(0o755)


def test_bsd_ctags_falls_back_to_tree_sitter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = tmp_path / "bin" / "ctags"
    _ctags_script(
        binary,
        "echo 'usage: ctags [-BFTaduwvx] [-f tagsfile] file ...' >&2\nexit 1",
    )
    monkeypatch.setenv("PATH", f"{binary.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_SYMBOLS", raising=False)
    out = tmp_path / "tags.json"
    out.write_text(
        '{"_type": "tag", "name": "f", "path": "./a.py", "line": 1, '
        '"kind": "function", "language": "Python"}\n',
        encoding="utf-8",
    )
    argv = tmp_path / "argv.json"
    monkeypatch.setenv(TREE_SITTER_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(out))
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    (tmp_path / "a.py").write_text("def f():\n    pass\n", encoding="utf-8")
    found = definitions(tmp_path, ["a.py"], "repo")
    assert not isinstance(found, ToolResult), getattr(found, "error", found)
    assert [item.name for item in found] == ["f"]
    assert argv.is_file()


def test_universal_ctags_on_path_is_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = tmp_path / "bin" / "ctags"
    tag = (
        '{"_type": "tag", "name": "f", "path": "./a.py", "line": 1, '
        '"kind": "function", "language": "Python"}'
    )
    _ctags_script(
        binary,
        'if [ "$1" = "--version" ]; then echo "Universal Ctags 6.1.0"; exit 0; fi\n'
        f"printf '%s\\n' '{tag}'",
    )
    monkeypatch.setenv("PATH", f"{binary.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_SYMBOLS", raising=False)
    (tmp_path / "a.py").write_text("def f():\n    pass\n", encoding="utf-8")
    found = definitions(tmp_path, ["a.py"], "repo")
    assert not isinstance(found, ToolResult), getattr(found, "error", found)
    assert [item.name for item in found] == ["f"]


def test_cold_grammar_cache_names_the_warm_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(TREE_SITTER_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_EXIT", "3")
    monkeypatch.setenv("FAKE_TOOL_STDERR", "symbols: grammars not cached (offline)")
    found = definitions(tmp_path, ["a.py"], "repo")
    assert isinstance(found, ToolResult)
    assert found.error.endswith("agent-practice-sprawl warm")
    assert "grammars not cached" in found.error


def test_warm_command_runs_the_helper_with_warm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = tmp_path / "argv.json"
    out = tmp_path / "out.txt"
    out.write_text("cached grammars: python\n", encoding="utf-8")
    monkeypatch.setenv(TREE_SITTER_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(out))
    assert cli.main(["warm", "--root", str(tmp_path)]) == 0
    assert json.loads(argv.read_text(encoding="utf-8")) == ["--warm"]
    assert "cached grammars" in capsys.readouterr().out
    monkeypatch.setenv("FAKE_TOOL_EXIT", "3")
    assert cli.main(["warm", "--root", str(tmp_path)]) == 2


def test_unknown_symbols_tool_is_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_SYMBOLS", "ctag")
    found = definitions(tmp_path, ("a.py",), "repo")
    assert isinstance(found, ToolResult)
    assert "AGENT_PRACTICE_SPRAWL_SYMBOLS='ctag'" in found.error


def test_definitions_failure_is_a_tool_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(TREE_SITTER_ENV, "/nonexistent-symbols-tool")
    found = definitions(tmp_path, ["a.py"], "repo")
    assert isinstance(found, ToolResult)
    assert not found.ok
    assert definitions(tmp_path, [], "repo") == []


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not on PATH")
def test_definitions_from_tree_sitter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(TREE_SITTER_ENV)
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "store.py").write_text(
        "class Store:\n    def get(self):\n        return 1\n\ndef store_v2():\n    pass\n",
        encoding="utf-8",
    )
    (tmp_path / "notes.txt").write_text("not code\n", encoding="utf-8")
    found = definitions(tmp_path, ["pkg/store.py", "notes.txt"], "repo")
    assert not isinstance(found, ToolResult), found.error
    assert found == [
        Definition("repo", "pkg/store.py", "Store", "class", 1),
        Definition("repo", "pkg/store.py", "get", "method", 2),
        Definition("repo", "pkg/store.py", "store_v2", "function", 5),
    ]


def test_leftover_counts_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "tags.json"
    out.write_text(
        '{"name": "load", "path": "./pkg/io.py", "line": 1, "kind": "function"}\n'
        '{"name": "load_v2", "path": "./pkg/io.py", "line": 4, "kind": "function"}\n',
        encoding="utf-8",
    )
    monkeypatch.setenv(TREE_SITTER_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(out))
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "io.py").write_text(
        "def load(): ...\n\n\ndef load_v2(): ...\n", encoding="utf-8"
    )
    (tmp_path / "pkg" / "app.py").write_text(
        "from pkg.io import load, load_v2\nload()\nload_v2()\n", encoding="utf-8"
    )
    inputs = ArchInputs(
        files=["pkg/app.py", "pkg/io.py"],
        edges=[edge("pkg/app.py", "pkg/io.py")],
        matches=[],
        graphed=[],
        tests=[],
    )
    seen = {"pkg/io.py::load": Seen("2026-09-01", 2)}
    found = leftover_counts(tmp_path, inputs, seen, TODAY)
    assert not isinstance(found, ToolResult)
    counts, extra = found
    assert counts == {
        VERSION_PAIR: {"pkg/io.py::load": 1},
        DEAD_SHIM: {},
        SHIM: {},
    }
    assert extra[PAIR_CALLERS_KEY] == {"pkg/io.py::load": 1}


# --- config -------------------------------------------------------------------


def test_architecture_table_parses() -> None:
    cfg = parse_config(
        "[architecture]\n"
        'seams = ["pkg/store.py::Store"]\n'
        'literal_allowlist = ["utf-8"]\n'
        'public_packages = ["pkg"]\n'
    )
    assert cfg.architecture.seams == ("pkg/store.py::Store",)
    assert cfg.architecture.literal_allowlist == ("utf-8",)
    assert cfg.architecture.public_packages == ("pkg",)
    assert parse_config("").architecture.seams == ()


def test_architecture_table_rejects_unknown_keys() -> None:
    with pytest.raises(ConfigError, match=r"\[architecture\]: unknown key seam"):
        parse_config('[architecture]\nseam = ["x"]\n')


def test_architecture_edits_are_config_changes(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo(
        {"agent-practice-sprawl.toml": '[architecture]\nseams = ["a.py::A"]\n'}
    )
    (root / "agent-practice-sprawl.toml").write_text(
        '[architecture]\nseams = ["a.py::A", "b.py::B"]\n', encoding="utf-8"
    )
    assert [(f.kind, f.identity) for f in config_changes(root)] == [
        ("config-change", "architecture.seams")
    ]
