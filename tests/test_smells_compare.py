"""Smells in measure, compare, the baseline and the report (plan 1b Task 6)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline, Entry, load_baseline
from agent_practice_sprawl.checks import measurement as measure_module
from agent_practice_sprawl.checks.details import section_severity
from agent_practice_sprawl.checks.measurement import measure, measurement_to_json
from agent_practice_sprawl.checks.model import (
    ALL_IDS_PREFIX,
    SharedInputs,
    Source,
)
from agent_practice_sprawl.checks.registry import REGISTRY
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.commands.report import render_text, with_fixes
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.findings import Finding, judged_sections
from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.ratchet.carry import follow_moves
from agent_practice_sprawl.ratchet.seeding import seed_baseline
from agent_practice_sprawl.ratchet.update import improve
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.records import Measurement, SourceResult
from agent_practice_sprawl.sidecar import ConfigError
from agent_practice_sprawl.smells.catalogue import (
    CATALOGUE_PATH,
    FULL_SUFFIX,
    load_catalogue,
)
from agent_practice_sprawl.smells.combine import (
    ASTGREP_SOURCE,
    COMBINED,
    FUNCTIONS_SOURCE,
    PRESENT_KEY,
    PYTHON_SOURCE,
    TS_SOURCE,
    combine_smells,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from agent_practice_sprawl.baseline import Counts
    from agent_practice_sprawl.config import Config

type GitRepo = Callable[[dict[str, str]], Path]

PLACEHOLDER = "smell-placeholder"
FIX = "Write the real body, or delete the stub; abstract methods and test code are exempt."
PLUGIN = Path(__file__).resolve().parents[1]
FAKE_TOOL = f"{sys.executable} {PLUGIN / 'tests' / 'fixtures' / 'fake_tool.py'}"


def cfg_of(text: str = "") -> Config:
    return parse_config("[growth]\n" + text)


def smell_m(
    counts: Mapping[str, dict[str, int]], present: Sequence[str] = ()
) -> Measurement:
    """A measurement where every given section was judged by the combiner.

    ``present`` lists the files and functions that exist this run, as
    ``path::<module>`` and ``path::function``.
    """
    cat = load_catalogue(CATALOGUE_PATH, cfg_of())
    return Measurement(
        module_lines={},
        counts=dict(counts),
        extra={PRESENT_KEY: list(present)},
        large_files={},
        unavailable={},
        sections_by_source={COMBINED: sorted(counts)},
        smell_fixes={smell.id: smell.fix for smell in cat.values()},
    )


def make_b(sections: Mapping[str, dict[str, int]]) -> Baseline:
    return Baseline(
        sections={
            name: {ident: Entry(value) for ident, value in ids.items()}
            for name, ids in sections.items()
        }
    )


def producer(name: str, out: Counts, *, cost: str = "fast") -> Source:
    """A smell producer that stores ``out`` as its counts, as the real ones do."""

    def run(_root: Path, _cfg: Config, shared: SharedInputs) -> SourceResult:
        shared.smells[name] = out
        return SourceResult(counts={}, extra={})

    return Source(name, "full" if cost == "full" else "fast", run)


def broken(name: str) -> Source:
    def run(_root: Path, _cfg: Config, _shared: SharedInputs) -> ToolResult:
        return failed(f"{name}: not found")

    return Source(name, "fast", run)


# --- the five named tests -------------------------------------------------


def test_new_placeholder_fails_known_one_passes() -> None:
    cfg = cfg_of('[smells.placeholder]\nseverity = "fail"\n')
    b = make_b({PLACEHOLDER: {"a.py::old": 1}})
    m = smell_m({PLACEHOLDER: {"a.py::old": 1, "a.py::new": 1}})
    findings = compare(m, b, cfg)
    assert findings == [
        Finding(PLACEHOLDER, "a.py::new", "1 place (baseline none)", "fail")
    ]
    shown = with_fixes(findings, m.smell_fixes)
    assert shown[0].detail == f"1 place (baseline none). Fix: {FIX}"
    assert render_text(shown, "enforce").splitlines()[0] == (
        f"FAIL {PLACEHOLDER} a.py::new: 1 place (baseline none). Fix: {FIX}"
    )


def test_every_smell_warns_until_promoted() -> None:
    cat = load_catalogue(CATALOGUE_PATH, cfg_of())
    assert cat
    for smell_id in cat:
        section = f"smell-{smell_id}"
        full = section + FULL_SUFFIX
        assert section_severity(section, cfg_of()) == "warn", smell_id
        assert section_severity(full, cfg_of()) == "warn", smell_id
        by_smell = cfg_of(f'[smells.{smell_id}]\nseverity = "fail"\n')
        by_section = cfg_of(f'[sections.{section}]\nseverity = "fail"\n')
        for cfg in (by_smell, by_section):
            assert section_severity(section, cfg) == "fail", smell_id
            assert section_severity(full, cfg) == "fail", smell_id
    # A smell that is off is never judged, so it has no severity to promote;
    # the default stays warn rather than failing.
    off = cfg_of('[smells.placeholder]\nseverity = "off"\n')
    assert section_severity(PLACEHOLDER, off) == "warn"


def test_split_file_carries_smells() -> None:
    section = "smell-todo-without-owner"
    b = make_b({section: {"big.py::parse": 1, "big.py::render": 2}})
    # big.py was split: render() moved to render.py with its two TODOs.
    measured = {section: {"big.py::parse": 1, "render.py::render": 2}}
    alive = ["big.py::<module>", "big.py::parse", "render.py::<module>"]
    m = smell_m(measured, [*alive, "render.py::render"])
    moved = follow_moves(b, m, {})
    assert compare(m, moved, cfg_of()) == []
    assert {k: e.value for k, e in moved.sections[section].items()} == {
        "big.py::parse": 1,
        "render.py::render": 2,
    }
    # Not a split: big.py still has render(), so render.py's TODOs are new.
    kept = smell_m(measured, [*alive, "big.py::render", "render.py::render"])
    assert [f.identity for f in compare(kept, follow_moves(b, kept, {}), cfg_of())] == [
        "render.py::render"
    ]


def test_fixed_smell_never_hides_a_new_one_in_another_file() -> None:
    section = "smell-placeholder"
    b = make_b({section: {"a.py::<module>": 1, "x.py::main": 1, "x.py::run#2": 1}})
    measured = {section: {"b.py::<module>": 1, "y.py::main": 1, "y.py::run#2": 1}}
    files = ["a.py", "b.py", "x.py", "y.py"]
    present = [f"{path}::<module>" for path in files]
    # x.py::run is still defined (once), so its #2 entry is not gone either.
    present += ["x.py::main", "y.py::main", "x.py::run", "y.py::run"]
    m = smell_m(measured, present)
    findings = compare(m, follow_moves(b, m, {}), cfg_of())
    assert [f.identity for f in findings] == [
        "b.py::<module>",
        "y.py::main",
        "y.py::run#2",
    ]
    # A real move still carries: x.py and a.py are gone.
    gone = smell_m(
        measured, ["b.py::<module>", "y.py::<module>", "y.py::main", "y.py::run"]
    )
    moved = follow_moves(b, gone, {})
    assert [f.identity for f in compare(gone, moved, cfg_of())] == []


def test_measure_publishes_smell_places_but_not_in_json(git_repo: GitRepo) -> None:
    root = git_repo({"a.py": "x\n", "tests/test_a.py": "y\n"})
    cfg = cfg_of('tests = ["tests/**"]\n')
    m = measure(root, cfg, registry=[producer(ASTGREP_SOURCE, {})])
    assert m.extra[PRESENT_KEY] == ["a.py::<module>", "tests/test_a.py::<module>"]
    assert PRESENT_KEY.startswith(ALL_IDS_PREFIX)
    extra = measurement_to_json(m)["extra"]
    assert is_object(extra)
    assert PRESENT_KEY not in extra


def test_count_increase_on_same_identity_fails() -> None:
    section = "smell-swallowed-exception"
    b = make_b({section: {"a.py::load": 1}})
    m = smell_m({section: {"a.py::load": 2}})
    promoted = cfg_of('[smells.swallowed-exception]\nseverity = "fail"\n')
    assert compare(m, b, promoted) == [
        Finding(section, "a.py::load", "2 places (baseline 1)", "fail")
    ]
    assert [f.severity for f in compare(m, b, cfg_of())] == ["warn"]


def test_off_severity_skips(git_repo: GitRepo) -> None:
    root = git_repo({"a.py": "x = 1\n"})
    cfg = cfg_of('[smells.placeholder]\nseverity = "off"\n')
    # Even if a producer still reported the smell, the combiner leaves it out.
    out = {PLACEHOLDER: {"a.py::<module>": 1}, "smell-vague-name": {}}
    m = measure(root, cfg, registry=[producer(ASTGREP_SOURCE, out)])
    assert PLACEHOLDER not in m.counts
    assert PLACEHOLDER not in judged_sections(m)
    assert "smell-vague-name" in judged_sections(m)
    b = make_b({PLACEHOLDER: {"a.py::<module>": 3}})
    assert compare(m, b, cfg) == []
    assert improve(b, m).sections[PLACEHOLDER] == {"a.py::<module>": Entry(3)}


# --- wiring: producers, the combiner, fast and full -----------------------


def test_registry_has_the_smell_producers() -> None:
    by_name = {s.name: s for s in REGISTRY}
    assert by_name[PYTHON_SOURCE].cost == "fast"
    assert by_name[ASTGREP_SOURCE].cost == "fast"
    assert by_name[FUNCTIONS_SOURCE].cost == "fast"
    assert by_name[TS_SOURCE].cost == "full"
    assert set(by_name[ASTGREP_SOURCE].requires) == {"astgrep", "lizard"}
    assert by_name[FUNCTIONS_SOURCE].requires == ("lizard",)
    # The producers own no section: the combiner writes every smell section.
    for name in (PYTHON_SOURCE, ASTGREP_SOURCE, FUNCTIONS_SOURCE, TS_SOURCE):
        assert by_name[name].sections == ()


def test_two_producers_of_one_smell_sum_per_identity() -> None:
    cat = load_catalogue(CATALOGUE_PATH, cfg_of())
    section = "smell-todo-without-owner"
    produced = {
        PYTHON_SOURCE: {section: {"a.py::f": 2}},
        ASTGREP_SOURCE: {section: {"b.rs::g": 1, "c.ts::<module>": 3}},
    }
    combined = combine_smells(cat, produced, {PYTHON_SOURCE, ASTGREP_SOURCE})
    # Producers read different languages, so their identities never meet
    # (test_smell_catalogue checks it); the union keeps every count.
    assert combined[section] == {"a.py::f": 2, "b.rs::g": 1, "c.ts::<module>": 3}


def test_a_smell_is_judged_only_when_every_fast_producer_ran() -> None:
    cat = load_catalogue(CATALOGUE_PATH, cfg_of())
    produced: dict[str, Counts] = {
        ASTGREP_SOURCE: {
            "smell-todo-without-owner": {"b.rs::g": 1},
            PLACEHOLDER: {"b.rs::g": 1},
        },
    }
    combined = combine_smells(cat, produced, {ASTGREP_SOURCE})
    # todo-without-owner also needs ruff (smells-python), which did not run:
    # judging the ast-grep half alone would drop every Python TODO to zero.
    assert "smell-todo-without-owner" not in combined
    assert combined[PLACEHOLDER] == {"b.rs::g": 1}


def test_eslint_places_live_in_a_full_only_section(git_repo: GitRepo) -> None:
    root = git_repo({"a.ts": "x\n", "a.py": "y\n"})
    section = "smell-swallowed-exception"
    py = producer(PYTHON_SOURCE, {section: {"a.py::f": 1}})
    ast = producer(ASTGREP_SOURCE, {section: {}})
    ts = producer(TS_SOURCE, {section: {"a.ts::g": 1}}, cost="full")
    registry = [py, ast, ts]
    fast = measure(root, cfg_of(), registry=registry)
    full = measure(root, cfg_of(), True, registry=registry)
    # The fast section has the same value in fast and full runs.
    assert fast.counts[section] == full.counts[section] == {"a.py::f": 1}
    assert section + FULL_SUFFIX not in judged_sections(fast)
    assert full.counts[section + FULL_SUFFIX] == {"a.ts::g": 1}
    # A fast run keeps the full-only entries; it never drops them to zero.
    b = make_b({section: {"a.py::f": 1}, section + FULL_SUFFIX: {"a.ts::g": 1}})
    assert improve(b, fast).sections[section + FULL_SUFFIX] == {"a.ts::g": Entry(1)}
    assert compare(fast, b, cfg_of()) == []


def test_failed_producer_keeps_its_smells_and_is_unavailable(
    git_repo: GitRepo,
) -> None:
    root = git_repo({"a.py": "x = 1\n"})
    ast = producer(ASTGREP_SOURCE, {PLACEHOLDER: {}, "smell-commented-out-code": {}})
    funcs = producer(FUNCTIONS_SOURCE, {"smell-too-many-parameters": {}})
    m = measure(root, cfg_of(), registry=[broken(PYTHON_SOURCE), ast, funcs])
    assert m.unavailable == {PYTHON_SOURCE: f"{PYTHON_SOURCE}: not found"}
    judged = judged_sections(m)
    # Every smell ruff or complexipy feeds is skipped, never judged empty.
    for section in (
        "smell-commented-out-code",
        "smell-swallowed-exception",
        "smell-cognitive-complexity",
        "smell-doc-signature-mismatch",
    ):
        assert section not in judged
    assert {PLACEHOLDER, "smell-too-many-parameters"} <= judged
    b = make_b({"smell-commented-out-code": {"a.py::<module>": 4}})
    kept = improve(b, m).sections["smell-commented-out-code"]
    assert kept == {"a.py::<module>": Entry(4)}
    tool = [f for f in compare(m, b, cfg_of()) if f.kind == "tool-unavailable"]
    assert [f.identity for f in tool] == [PYTHON_SOURCE]


def test_generated_and_vendored_files_have_no_function_smells(
    git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = git_repo({"gen/a.py": "x\n", "vendor/b.py": "y\n", "src/c.py": "z\n"})
    rows = "".join(
        f'10,3,50,7,10,"f@1-10@{path}","{path}","f","f( a )",1,10\n'
        for path in ("gen/a.py", "vendor/b.py", "src/c.py")
    )
    (tmp_path / "lizard.csv").write_text(rows, encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(tmp_path / "lizard.csv"))
    cfg = cfg_of('generated = ["gen/**"]\nvendor = ["vendor/**"]\n')
    chosen = [s for s in REGISTRY if s.name in {"lizard", FUNCTIONS_SOURCE}]
    m = measure(root, cfg, registry=chosen)
    assert m.counts["smell-too-many-parameters"] == {"src/c.py::f": 1}


def test_seeding_adds_smell_sections_to_an_old_baseline_once() -> None:
    old = make_b({"functions": {"a.py::f": 20}})
    m = smell_m({PLACEHOLDER: {"a.py::f": 1}, "smell-vague-name": {}})
    seeded, findings = seed_baseline(old, m, cfg_of())
    assert [(f.kind, f.identity, f.severity) for f in findings] == [
        ("baseline", PLACEHOLDER, "warn"),
        ("baseline", "smell-vague-name", "warn"),
    ]
    assert compare(m, seeded, cfg_of()) == []
    again, more = seed_baseline(improve(seeded, m), m, cfg_of())
    assert more == []
    assert compare(m, again, cfg_of()) == []


def test_fix_is_added_to_seed_and_full_findings_only_where_it_belongs() -> None:
    m = smell_m({})
    findings = [
        Finding("baseline", PLACEHOLDER, "seeded section (1 entries)", "warn"),
        Finding(PLACEHOLDER + FULL_SUFFIX, "a.ts::f", "1 place", "warn"),
        Finding("functions", "a.py::f", "cyclomatic 20", "fail"),
    ]
    shown = with_fixes(findings, m.smell_fixes)
    assert shown[0] == findings[0]
    assert shown[1].detail == f"1 place. Fix: {FIX}"
    assert shown[2] == findings[2]


def fake_fast_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Quiet lizard, jscpd and ast-grep; no grimp or depcruise."""
    (tmp_path / "quiet.json").write_text('{"duplicates": []}', encoding="utf-8")
    (tmp_path / "lizard.csv").write_text("", encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", FAKE_TOOL)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(tmp_path / "lizard.csv"))
    monkeypatch.setenv("FAKE_TOOL_REPORT", str(tmp_path / "quiet.json"))
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", "true")
    for name in ("GRIMP", "DEPCRUISE"):
        monkeypatch.setenv(f"AGENT_PRACTICE_SPRAWL_{name}", "/nonexistent")


def _empty_python_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ruff, pydoclint and complexipy that succeed and report nothing."""
    empty_json = tmp_path / "empty.json"
    empty_json.write_text("[]", encoding="utf-8")
    empty_text = tmp_path / "empty.txt"
    empty_text.write_text("", encoding="utf-8")
    fake = f"{sys.executable} {PLUGIN / 'tests' / 'fixtures' / 'fake_smell_tool.py'}"
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_RUFF", f"{fake} {empty_json} - 0")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_PYDOCLINT", f"{fake} {empty_text} - 0")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_COMPLEXIPY", f"{fake} - {empty_json} 0")


def test_init_writes_other_sources_when_a_smell_producer_is_unavailable(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = git_repo({"src/a.py": "x = 1\n", "AGENTS.md": "# a\n"})
    fake_fast_tools(tmp_path, monkeypatch)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_RUFF", str(tmp_path / "no-such-ruff"))
    assert main(["init", "--root", str(root)]) == 0, capsys.readouterr()
    out = capsys.readouterr().out
    assert (
        "wrote agent-practice-sprawl.toml and .agent-practice-sprawl/baseline.json"
        in out
    )
    assert f"source {PYTHON_SOURCE} (" in out
    assert "was not seeded" in out
    assert (root / "agent-practice-sprawl.toml").is_file()
    baseline = load_baseline(root)
    assert "functions" in baseline.sections
    assert "smell-doc-signature-mismatch" not in baseline.sections
    assert "smell-swallowed-exception" not in baseline.sections

    _empty_python_tools(tmp_path, monkeypatch)
    assert main(["check", "--root", str(root), "--no-update"]) == 0
    check_out = capsys.readouterr().out
    assert "baseline smell-doc-signature-mismatch: seeded section" in check_out
    assert f"tool-unavailable {PYTHON_SOURCE}" not in check_out


def test_init_ignores_an_unavailable_source_that_feeds_nothing(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = git_repo({"src/a.py": "x = 1\n", "AGENTS.md": "# a\n"})
    fake_fast_tools(tmp_path, monkeypatch)
    monkeypatch.setattr(measure_module, "REGISTRY", [*REGISTRY, broken("idle")])
    assert main(["init", "--root", str(root)]) == 0, capsys.readouterr()
    assert "unavailable sources: idle" in capsys.readouterr().out


def test_full_smell_section_key_is_a_config_error() -> None:
    with pytest.raises(ConfigError, match=r"\[sections\.smell-placeholder\]"):
        cfg_of('[sections.smell-placeholder-full]\nseverity = "fail"\n')


# --- end to end with the real tools ---------------------------------------

E2E_SOURCE = '''\
"""A small module with existing smells."""


def load(path):
    try:
        return open(path).read()
    except Exception:
        pass


def todo():
    pass
'''
NEW_PLACEHOLDER = "\n\ndef later():\n    pass\n"


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("uvx") is None, reason="uvx is not on PATH")
def test_init_baselines_existing_smells_then_a_new_one_warns_then_fails(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name in ("RUFF", "PYDOCLINT", "COMPLEXIPY", "LIZARD", "ASTGREP"):
        monkeypatch.delenv(f"AGENT_PRACTICE_SPRAWL_{name}", raising=False)
    for name in ("GRIMP", "DEPCRUISE", "JSCPD"):
        monkeypatch.setenv(f"AGENT_PRACTICE_SPRAWL_{name}", "/nonexistent")
    root = git_repo({"app.py": E2E_SOURCE, "AGENTS.md": "# a\n"})
    # jscpd is not under test here; stand in a quiet one.
    report = root.parent / "jscpd.json"
    report.write_text('{"duplicates": []}', encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_REPORT", str(report))
    assert main(["init", "--root", str(root)]) == 0, capsys.readouterr()
    baseline = load_baseline(root)
    assert baseline.sections[PLACEHOLDER] == {"app.py::todo": Entry(1)}
    assert baseline.sections["smell-swallowed-exception"] == {"app.py::load": Entry(1)}
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "baseline")
    capsys.readouterr()

    assert main(["check", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "smell-" not in out, out
    assert "tool-unavailable" not in out, out
    assert out.strip().splitlines()[-1].startswith("0 fail"), out

    with (root / "app.py").open("a", encoding="utf-8") as handle:
        handle.write(NEW_PLACEHOLDER)
    assert main(["check", "--root", str(root), "--no-update"]) == 0
    out = capsys.readouterr().out
    assert f"WARN {PLACEHOLDER} app.py::later: 1 place (baseline none). Fix: {FIX}" in (
        out.splitlines()
    ), out

    toml = root / "agent-practice-sprawl.toml"
    text = toml.read_text(encoding="utf-8").replace('"observe"', '"enforce"')
    toml.write_text(text + '\n[smells.placeholder]\nseverity = "fail"\n', "utf-8")
    assert main(["check", "--root", str(root), "--no-update"]) == 1
    out = capsys.readouterr().out
    assert f"FAIL {PLACEHOLDER} app.py::later" in out, out
