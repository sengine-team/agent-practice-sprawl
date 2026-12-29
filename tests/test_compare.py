from __future__ import annotations

import json
import os
import stat
import subprocess
from dataclasses import replace
from datetime import date
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl import cli
from agent_practice_sprawl.baseline import (
    BASELINE_PATH,
    Baseline,
    BaselineError,
    Entry,
    load_baseline,
    save_baseline,
)
from agent_practice_sprawl.checks.model import UNPACKAGED_PYTHON
from agent_practice_sprawl.commands.config_history import config_changes
from agent_practice_sprawl.commands.findings_text import format_findings
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.commands.report import render_text
from agent_practice_sprawl.config import Config, Module, Severity
from agent_practice_sprawl.config.model import CycleAllowance, Hygiene
from agent_practice_sprawl.cycles.check import (
    CYCLE_NOTES,
    CYCLE_PATHS,
    MODULE_CYCLES,
    module_cycles,
)
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.ratchet.carry import follow_moves
from agent_practice_sprawl.ratchet.update import (
    Acceptance,
    AcceptError,
    accept,
    improve,
)
from agent_practice_sprawl.readers.graph import GRAPH_RULE, FileEdge
from agent_practice_sprawl.records import Measurement

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

TODAY = date(2026, 11, 23)
SOURCES = {"lizard": ["functions"], "jscpd": ["clones"], "graph": ["edges"]}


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


def make_m(
    counts: Mapping[str, dict[str, int]],
    *,
    module_lines: dict[str, int] | None = None,
    extra: dict[str, object] | None = None,
    large_files: dict[str, int] | None = None,
    unavailable: dict[str, str] | None = None,
    sections_by_source: dict[str, list[str]] | None = None,
) -> Measurement:
    by_source = dict(SOURCES) if sections_by_source is None else sections_by_source
    for section in counts:
        if not any(section in owned for owned in by_source.values()):
            by_source[section] = [section]
    return Measurement(
        module_lines=module_lines or {},
        counts=dict(counts),
        extra=extra or {},
        large_files=large_files or {},
        unavailable=unavailable or {},
        sections_by_source=by_source,
    )


def make_b(sections: Mapping[str, dict[str, int]]) -> Baseline:
    return Baseline(
        sections={
            name: {ident: Entry(value) for ident, value in ids.items()}
            for name, ids in sections.items()
        }
    )


def values(b: Baseline) -> dict[str, dict[str, int]]:
    return {
        name: {ident: entry.value for ident, entry in ids.items()}
        for name, ids in b.sections.items()
    }


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    )
    return done.stdout


def test_new_identity_in_any_section_uses_section_severity() -> None:
    cfg = make_cfg(section_severity={"clones": "warn"})
    m = make_m(
        {
            "functions": {"a.py::f": 20},
            "clones": {"a.py <> b.py": 14},
            "edges": {"a -> b : b/y.py": 1},
            "smells": {"a.py::f#placeholder": 1},
        },
        sections_by_source={**SOURCES, "ast-grep": ["smells"]},
    )
    findings = compare(m, make_b({}), cfg)
    assert findings == [
        Finding("edges", "a -> b : b/y.py", "new import across modules", "fail"),
        Finding(
            "functions", "a.py::f", "cyclomatic 20 (baseline none, limit 15)", "fail"
        ),
        Finding("clones", "a.py <> b.py", "14 copied lines (baseline none)", "warn"),
        Finding("smells", "a.py::f#placeholder", "1 (baseline none)", "warn"),
    ]


def test_known_same_value_passes_higher_fails() -> None:
    b = make_b({"functions": {"a.py::f": 18, "a.py::g": 18}, "clones": {"x <> y": 9}})
    m = make_m({"functions": {"a.py::f": 18, "a.py::g": 20}, "clones": {"x <> y": 8}})
    assert compare(m, b, make_cfg()) == [
        Finding(
            "functions", "a.py::g", "cyclomatic 20 (baseline 18, limit 15)", "fail"
        ),
    ]


def test_improve_drops_and_lowers_never_raises_across_sections() -> None:
    b = make_b(
        {
            "functions": {"a.py::f": 18, "a.py::gone": 30, "a.py::g": 16},
            "clones": {"x <> y": 20, "p <> q": 5},
            "edges": {"a -> b : b/y.py": 1},
        }
    )
    b.sections["functions"]["a.py::f"] = Entry(18, "kept for now: legacy parser", "d")
    m = make_m(
        {
            "functions": {"a.py::f": 17, "a.py::g": 19, "a.py::new": 40},
            "clones": {"x <> y": 12, "p <> q": 5},
            "edges": {},
        }
    )
    before = values(b)
    improved = improve(b, m)
    assert values(improved) == {
        "functions": {"a.py::f": 17, "a.py::g": 16},
        "clones": {"x <> y": 12, "p <> q": 5},
        "edges": {},
    }
    assert improved.sections["functions"]["a.py::f"].reason == (
        "kept for now: legacy parser"
    )
    assert values(b) == before


def test_unavailable_source_keeps_its_sections() -> None:
    b = make_b({"functions": {"a.py::f": 18}, "clones": {"x <> y": 20}})
    m = make_m(
        {"clones": {"x <> y": 30}},
        unavailable={"lizard": "timeout"},
    )
    findings = compare(m, b, make_cfg())
    assert findings == [
        Finding("clones", "x <> y", "30 copied lines (baseline 20)", "fail"),
        Finding("tool-unavailable", "lizard", "timeout", "warn"),
    ]
    assert values(improve(b, m)) == {
        "functions": {"a.py::f": 18},
        "clones": {"x <> y": 20},
    }


def test_section_of_source_not_run_is_kept() -> None:
    b = make_b({"smells": {"a.py::f#x": 2}, "functions": {"a.py::f": 18}})
    m = make_m({"functions": {}})
    assert compare(m, b, make_cfg()) == []
    assert values(improve(b, m)) == {"smells": {"a.py::f#x": 2}, "functions": {}}


def test_git_rename_carries_entries_in_every_section() -> None:
    b = make_b(
        {
            "functions": {"old.py::f": 18, "keep.py::g": 16},
            "clones": {"keep.py <> old.py": 14},
            "edges": {"a -> b : old.py": 1},
            "smells": {"old.py::f#todo": 2},
        }
    )
    m = make_m(
        {
            "functions": {"z/new.py::f": 18, "keep.py::g": 16},
            "clones": {"keep.py <> z/new.py": 14},
            "edges": {"a -> b : z/new.py": 1},
            "smells": {"z/new.py::f#todo": 2},
        }
    )
    moved = follow_moves(b, m, {"old.py": "z/new.py"})
    assert values(moved) == {
        "functions": {"z/new.py::f": 18, "keep.py::g": 16},
        "clones": {"keep.py <> z/new.py": 14},
        "edges": {"a -> b : z/new.py": 1},
        "smells": {"z/new.py::f#todo": 2},
    }
    assert compare(m, moved, make_cfg()) == []
    assert "old.py::f" in b.sections["functions"]


def test_clone_pair_resorted_after_rename() -> None:
    b = make_b({"clones": {"b.py <> m.py": 14}})
    m = make_m({"clones": {"a.py <> m.py": 14}})
    moved = follow_moves(b, m, {"b.py": "a.py"})
    assert values(moved) == {"clones": {"a.py <> m.py": 14}}


def test_split_file_followed_by_unique_name_and_subkey() -> None:
    b = make_b(
        {
            "smells": {"big.py::f#placeholder": 3},
            "functions": {"big.py::f": 18, "big.py::g": 20},
        }
    )
    m = make_m(
        {
            "smells": {"part.py::f#placeholder": 2, "part.py::f#todo": 1},
            "functions": {"part.py::f": 17, "other.py::g": 25},
        }
    )
    moved = follow_moves(b, m, {})
    assert values(moved) == {
        "smells": {"part.py::f#placeholder": 3},
        "functions": {"part.py::f": 18, "big.py::g": 20},
    }


def test_function_simplified_below_limit_is_not_carried_over() -> None:
    b = make_b({"functions": {"a.py::main": 30}})
    m = make_m(
        {"functions": {"b.py::main": 20}},
        extra={"all_ids:functions": ["a.py::main", "b.py::main"]},
    )
    moved = follow_moves(b, m, {})
    assert values(moved) == {"functions": {"a.py::main": 30}}
    assert compare(m, moved, make_cfg()) == [
        Finding(
            "functions", "b.py::main", "cyclomatic 20 (baseline none, limit 15)", "fail"
        ),
    ]


def test_ambiguous_name_not_followed() -> None:
    b = make_b({"functions": {"big.py::f": 18}})
    m = make_m({"functions": {"a.py::f": 16, "b.py::f": 17}})
    moved = follow_moves(b, m, {})
    assert values(moved) == {"functions": {"big.py::f": 18}}


def test_accept_rejects_short_and_repeated_reason() -> None:
    b = make_b({"functions": {"a.py::g": 16}})
    b.sections["functions"]["a.py::g"] = Entry(
        16, "legacy parser kept until rewrite", "x"
    )
    m = make_m({"functions": {"a.py::f": 20, "a.py::g": 16}})
    with pytest.raises(AcceptError, match="at least 5 words"):
        accept(b, m, "functions", "a.py::f", Acceptance("too short reason", TODAY))
    with pytest.raises(AcceptError, match="differ"):
        accept(
            b,
            m,
            "functions",
            "a.py::f",
            Acceptance("Legacy  parser kept until rewrite", TODAY),
        )
    done = accept(
        b,
        m,
        "functions",
        "a.py::f",
        Acceptance("parser grows until the split lands", TODAY),
    )
    assert done.sections["functions"]["a.py::f"] == Entry(
        20, "parser grows until the split lands", "2026-11-23"
    )
    assert "a.py::f" not in b.sections["functions"]


def test_accept_identity_missing_is_error() -> None:
    m = make_m({"functions": {"a.py::f": 20}})
    with pytest.raises(AcceptError, match="not in the current measurement"):
        accept(
            make_b({}),
            m,
            "functions",
            "a.py::nope",
            Acceptance("one two three four five", TODAY),
        )
    with pytest.raises(AcceptError, match="not in the current measurement"):
        accept(
            make_b({}),
            m,
            "clones",
            "a.py::f",
            Acceptance("one two three four five", TODAY),
        )


def test_module_budget_warn_at_90_and_fail_over_100() -> None:
    cfg = make_cfg(
        modules=(
            Module("under", ("u/**",), 100, "r"),
            Module("near", ("n/**",), 100, "r"),
            Module("over", ("o/**",), 100, "r"),
            Module("empty", ("e/**",), 0, "r"),
        )
    )
    m = make_m(
        {},
        module_lines={
            "under": 89,
            "near": 90,
            "over": 101,
            "empty": 0,
            "unassigned": 7,
        },
    )
    assert compare(m, make_b({}), cfg) == [
        Finding("module-budget", "over", "101 lines of budget 100", "fail"),
        Finding("module-budget", "near", "90 lines of budget 100", "warn"),
    ]


def test_unassigned_with_budget_is_checked() -> None:
    cfg = make_cfg(modules=(Module("unassigned", ("nothing/**",), 0, "r"),))
    m = make_m({}, module_lines={"unassigned": 3})
    assert compare(m, make_b({}), cfg) == [
        Finding("module-budget", "unassigned", "3 lines of budget 0", "fail"),
    ]


def test_unpackaged_python_files_give_graph_coverage_warning() -> None:
    m = make_m({}, extra={UNPACKAGED_PYTHON: 3})
    assert compare(m, make_b({}), make_cfg()) == [
        Finding(
            "graph-coverage",
            "python",
            "3 Python files not in any package; imports between them are not checked",
            "warn",
        ),
    ]
    assert (
        compare(make_m({}, extra={UNPACKAGED_PYTHON: 0}), make_b({}), make_cfg()) == []
    )


def test_non_ratcheted_findings_from_extras() -> None:
    m = make_m(
        {},
        extra={
            "rejected": {"plugins": ["src/plugins/a.py"]},
            "boundaries": {"core": "pass", "ui": "fail", "db": "error: x: not found"},
            "hygiene": ["missing README.md"],
        },
        large_files={"big.py": 900},
        unavailable={"jscpd": "npx: not found"},
    )
    assert compare(m, make_b({}), make_cfg()) == [
        Finding("boundary", "db", "error: x: not found", "fail"),
        Finding("boundary", "ui", "command failed", "fail"),
        Finding("hygiene", "missing README.md", "hygiene item failed", "fail"),
        Finding("rejected", "plugins", "present: src/plugins/a.py", "fail"),
        Finding("large-file", "big.py", "900 lines (warn above 800)", "warn"),
        Finding("tool-unavailable", "jscpd", "npx: not found", "warn"),
    ]


def test_baseline_roundtrip_is_sorted_and_stable(tmp_path: Path) -> None:
    b = make_b({"functions": {"b.py::f": 18, "a.py::f": 16}, "clones": {}})
    b.sections["functions"]["a.py::f"] = Entry(
        16, "five words of good reason", "2026-11-23"
    )
    assert load_baseline(tmp_path) == Baseline(sections={})
    save_baseline(tmp_path, b)
    path = tmp_path / BASELINE_PATH
    text = path.read_text(encoding="utf-8")
    assert text.endswith("}\n")
    assert json.loads(text) == {
        "version": 1,
        "graph_rule": 0,
        "sections": {
            "clones": {},
            "functions": {
                "a.py::f": {
                    "accepted": "2026-11-23",
                    "reason": "five words of good reason",
                    "value": 16,
                },
                "b.py::f": {"value": 18},
            },
        },
    }
    assert text == json.dumps(json.loads(text), indent=2, sort_keys=True) + "\n"
    assert load_baseline(tmp_path) == b
    save_baseline(tmp_path, load_baseline(tmp_path))
    assert path.read_text(encoding="utf-8") == text
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o644
    assert [p.name for p in path.parent.iterdir()] == ["baseline.json"]


def test_bad_baseline_is_error(tmp_path: Path) -> None:
    path = tmp_path / BASELINE_PATH
    path.parent.mkdir()
    path.write_text('{"version": 2, "sections": {}}\n', encoding="utf-8")
    with pytest.raises(BaselineError):
        load_baseline(tmp_path)


@pytest.mark.parametrize("value", ['"1"', "-1", "true"])
def test_bad_graph_rule_is_error(tmp_path: Path, value: str) -> None:
    path = tmp_path / BASELINE_PATH
    path.parent.mkdir()
    text = f'{{"version": 1, "graph_rule": {value}, "sections": {{}}}}\n'
    path.write_text(text, encoding="utf-8")
    with pytest.raises(BaselineError, match="graph_rule"):
        load_baseline(tmp_path)


def test_graph_rule_round_trips_and_survives_improve(tmp_path: Path) -> None:
    b = replace(make_b({"edges": {"a -> b : b.py": 1}}), graph_rule=GRAPH_RULE)
    save_baseline(tmp_path, b)
    loaded = load_baseline(tmp_path)
    assert loaded.graph_rule == GRAPH_RULE
    assert improve(loaded, make_m({"edges": {}})).graph_rule == GRAPH_RULE


def test_config_change_reports_any_changed_key_path(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    toml = (
        '[growth]\nmode = "observe"\n\n'
        '[[module]]\nname = "proofs"\npaths = ["p/**"]\nbudget_lines = 100\nreason = "r"\n'
    )
    root = git_repo({"agent-practice-sprawl.toml": toml})
    save_baseline(root, make_b({"functions": {"a.py::f": 18, "a.py::g": 16}}))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "baseline")
    (root / "agent-practice-sprawl.toml").write_text(
        toml.replace('"observe"', '"enforce"').replace("100", "150")
        + '\n[smells.placeholder]\nseverity = "fail"\n',
        encoding="utf-8",
    )
    save_baseline(
        root, make_b({"functions": {"a.py::f": 20, "a.py::g": 15, "a.py::h": 17}})
    )
    assert config_changes(root) == [
        Finding("config-change", "baseline:functions/a.py::f", "18 -> 20", "warn"),
        Finding("config-change", "baseline:functions/a.py::h", "none -> 17", "warn"),
        Finding("config-change", "growth.mode", '"observe" -> "enforce"', "warn"),
        Finding("config-change", "module.proofs.budget_lines", "100 -> 150", "warn"),
        Finding(
            "config-change", "smells.placeholder.severity", 'none -> "fail"', "warn"
        ),
    ]


def test_config_change_without_head_is_silent(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    (tmp_path / "agent-practice-sprawl.toml").write_text(
        '[growth]\nmode = "observe"\ncyclomatic_limit = 9\nwarn_lines = 9\n', "utf-8"
    )
    save_baseline(tmp_path, make_b({"functions": {"a.py::f": 18, "a.py::g": 16}}))
    assert config_changes(tmp_path) == []


def test_config_change_untracked_files_are_silent_until_committed(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"a.py": "x = 1\n"})
    (root / "agent-practice-sprawl.toml").write_text(
        '[growth]\nmode = "observe"\n\n[hygiene]\npytest_timeout = true\n', "utf-8"
    )
    save_baseline(root, make_b({"functions": {"a.py::f": 18}, "clones": {"x": 3}}))
    assert config_changes(root) == []
    git(root, "add", "agent-practice-sprawl.toml")
    git(root, "commit", "-q", "-m", "config only")
    assert config_changes(root) == []
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "baseline")
    assert config_changes(root) == []
    (root / "agent-practice-sprawl.toml").write_text(
        '[growth]\nmode = "enforce"\n\n[hygiene]\npytest_timeout = true\n', "utf-8"
    )
    assert config_changes(root) == [
        Finding("config-change", "growth.mode", '"observe" -> "enforce"', "warn"),
    ]


def test_config_change_works_from_a_subdirectory(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    toml = '[growth]\nmode = "observe"\n'
    root = git_repo({"sub/agent-practice-sprawl.toml": toml})
    sub = root / "sub"
    assert config_changes(sub) == []
    (sub / "agent-practice-sprawl.toml").write_text(
        toml.replace("observe", "enforce"), "utf-8"
    )
    assert config_changes(sub) == [
        Finding("config-change", "growth.mode", '"observe" -> "enforce"', "warn"),
    ]


def test_render_text_keeps_all_fails_and_summarizes_warns_by_kind() -> None:
    fails = [
        Finding("functions", f"f{i}.py::fn", f"cyclomatic {20 + i}", "fail")
        for i in range(7)
    ]
    budgets = [
        Finding("module-budget", f"m{i}", f"{91 + i} lines of budget 100", "warn")
        for i in range(7)
    ]
    smells = [
        Finding("smell-narrating-comment", f"s{i}.py::f", f"{i + 1} places", "warn")
        for i in range(6)
    ]
    small = [Finding("scope", "only", "seeded new module only", "warn")]
    lines = render_text([*fails, *budgets, *smells, *small], "enforce").splitlines()
    for fail in fails:
        assert f"FAIL {fail.kind} {fail.identity}: {fail.detail}" in lines
    assert "WARN module-budget (7 warnings, showing top 5):" in lines
    budget_idx = lines.index("WARN module-budget (7 warnings, showing top 5):")
    assert lines[budget_idx + 1 : budget_idx + 6] == [
        "WARN module-budget m6: 97 lines of budget 100",
        "WARN module-budget m5: 96 lines of budget 100",
        "WARN module-budget m4: 95 lines of budget 100",
        "WARN module-budget m3: 94 lines of budget 100",
        "WARN module-budget m2: 93 lines of budget 100",
    ]
    assert "WARN smell-narrating-comment (6 warnings, showing top 5):" in lines
    smell_idx = lines.index("WARN smell-narrating-comment (6 warnings, showing top 5):")
    assert lines[smell_idx + 1 : smell_idx + 6] == [
        "WARN smell-narrating-comment s5.py::f: 6 places",
        "WARN smell-narrating-comment s4.py::f: 5 places",
        "WARN smell-narrating-comment s3.py::f: 4 places",
        "WARN smell-narrating-comment s2.py::f: 3 places",
        "WARN smell-narrating-comment s1.py::f: 2 places",
    ]
    assert "WARN scope only: seeded new module only" in lines
    assert (
        "3 more WARN lines omitted; pass --all-warnings or --verbose to show all"
        in lines
    )
    assert lines[-1] == "7 fail, 14 warn (enforce: blocking)"


def test_an_unmeasured_check_is_never_left_out_of_the_summary() -> None:
    findings = [
        Finding("tool-unavailable", f"source{n}", "crashed", "warn") for n in range(9)
    ]
    text = "\n".join(format_findings(findings))
    assert all(f"source{n}: crashed" in text for n in range(9))
    assert "omitted" not in text


def test_render_text_singular_footer_and_all_warnings_override() -> None:
    warns = [
        Finding("scope", f"mod{i}", f"seeded new module mod{i}", "warn")
        for i in range(6)
    ]
    summary = render_text(warns, "observe").splitlines()
    assert summary[0] == "WARN scope (6 warnings, showing top 5):"
    assert summary[1:6] == [
        f"WARN scope mod{i}: seeded new module mod{i}" for i in range(5)
    ]
    assert (
        summary[6]
        == "1 more WARN line omitted; pass --all-warnings or --verbose to show all"
    )
    assert summary[7] == "0 fail, 6 warn (observe: not blocking)"
    full = render_text(warns, "observe", all_warnings=True).splitlines()
    assert full == [
        *[f"WARN scope mod{i}: seeded new module mod{i}" for i in range(6)],
        "0 fail, 6 warn (observe: not blocking)",
    ]


def test_check_cli_filters_warns_by_default_and_honors_all_warnings_verbose_json(
    git_repo: Callable[[dict[str, str]], Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    files = {
        f"m{i}/a.py": "".join(f"x{n} = {n}\n" for n in range(95)) for i in range(7)
    }
    modules = "\n".join(
        f'[[module]]\nname = "m{i}"\npaths = ["m{i}/**"]\nbudget_lines = 100\nreason = "seed"\n'
        for i in range(7)
    )
    files["agent-practice-sprawl.toml"] = f'[growth]\nmode = "observe"\n\n{modules}'
    root = git_repo(files)
    save_baseline(root, make_b({}))

    assert cli.main(["check", "--no-update", "--root", str(root)]) == 0
    default_out = capsys.readouterr().out
    assert "WARN module-budget (7 warnings, showing top 5):" in default_out
    assert (
        "more WARN lines omitted; pass --all-warnings or --verbose to show all"
        in default_out
    )

    assert (
        cli.main(["check", "--no-update", "--all-warnings", "--root", str(root)]) == 0
    )
    all_out = capsys.readouterr().out
    assert "omitted" not in all_out
    assert "source " not in all_out
    for i in range(7):
        assert f"WARN module-budget m{i}: 95 lines of budget 100" in all_out

    assert cli.main(["check", "--no-update", "--verbose", "--root", str(root)]) == 0
    verbose_out = capsys.readouterr().out
    assert "omitted" not in verbose_out
    assert "source " in verbose_out

    assert (
        cli.main(["check", "--no-update", "--format", "json", "--root", str(root)]) == 0
    )
    data = json.loads(capsys.readouterr().out)
    budget_warns = [f for f in data["findings"] if f["kind"] == "module-budget"]
    assert len(budget_warns) == 7


def test_format_findings_ranks_expiring_and_near_ceiling_and_validates_limit() -> None:
    expiring = [
        Finding(
            "expiring",
            f"e{i}",
            f"expires {2026 + (i % 2)}-01-01 ({d} days left); within 30 days",
            "warn",
        )
        for i, d in enumerate((25, 2, 18, 1, 9, 14))
    ]
    shown = format_findings(expiring)
    assert shown[1:6] == [
        "WARN expiring e3: expires 2027-01-01 (1 days left); within 30 days",
        "WARN expiring e1: expires 2027-01-01 (2 days left); within 30 days",
        "WARN expiring e4: expires 2026-01-01 (9 days left); within 30 days",
        "WARN expiring e5: expires 2027-01-01 (14 days left); within 30 days",
        "WARN expiring e2: expires 2026-01-01 (18 days left); within 30 days",
    ]
    near = [
        Finding(
            "near-ceiling",
            f"m{i}",
            f"{lines} source lines are {pct}% of hard_max_module_lines 2000; above 90%",
            "warn",
        )
        for i, (lines, pct) in enumerate(
            ((1900, 95), (1820, 91), (990, 99), (1920, 96), (1840, 92), (970, 97))
        )
    ]
    near_shown = format_findings(near)
    assert [line.split(":")[0] for line in near_shown[1:6]] == [
        "WARN near-ceiling m2",
        "WARN near-ceiling m5",
        "WARN near-ceiling m3",
        "WARN near-ceiling m0",
        "WARN near-ceiling m4",
    ]
    for bad in (0, -1):
        with pytest.raises(ValueError, match="max_warns_per_kind"):
            format_findings(expiring, max_warns_per_kind=bad)


# Section module-cycles (plan 2026-12-18-cycle-scc-private-access unit U5).


def _cycle_module(name: str, *allowed: str) -> Module:
    return Module(
        name=name,
        paths=(f"{name}/**",),
        budget_lines=100,
        reason="test",
        cycles_allowed=tuple(CycleAllowance(a, "test") for a in allowed),
    )


def _cycle_cfg(*modules: Module) -> Config:
    return make_cfg(modules=modules)


CYCLE_EDGES = [FileEdge("a/x.py", "b/y.py"), FileEdge("b/y.py", "a/z.py")]


def _cycle_findings(
    cfg: Config, edges: list[FileEdge], base: dict[str, int]
) -> list[Finding]:
    found = module_cycles(cfg, edges)
    extra: dict[str, object] = {
        CYCLE_PATHS: found.paths,
        CYCLE_NOTES: list(found.notes),
    }
    m = make_m({MODULE_CYCLES: found.counts}, extra=extra)
    return [
        f
        for f in compare(m, make_b({MODULE_CYCLES: base}), cfg)
        if f.kind == MODULE_CYCLES
    ]


def test_cycle_is_keyed_by_sorted_modules_and_valued_by_edges() -> None:
    found = module_cycles(
        _cycle_cfg(_cycle_module("a"), _cycle_module("b")), CYCLE_EDGES
    )
    assert found.counts == {"a+b": 2}
    assert found.paths == {
        "a+b": "a -> b (a/x.py -> b/y.py); b -> a (b/y.py -> a/z.py)"
    }
    assert found.notes == ()


def test_tests_and_unassigned_are_left_out() -> None:
    edges = [FileEdge("a/x.py", "elsewhere/q.py"), FileEdge("elsewhere/q.py", "a/x.py")]
    assert module_cycles(_cycle_cfg(_cycle_module("a")), edges).counts == {}


def test_new_cycle_warns_with_the_hops() -> None:
    cfg = _cycle_cfg(_cycle_module("a"), _cycle_module("b"))
    findings = _cycle_findings(cfg, CYCLE_EDGES, base={})
    assert len(findings) == 1
    assert findings[0].identity == "a+b"
    assert findings[0].severity == "warn"
    assert "a/x.py -> b/y.py" in findings[0].detail


def test_larger_cycle_is_reported() -> None:
    cfg = _cycle_cfg(_cycle_module("a"), _cycle_module("b"))
    assert [f.identity for f in _cycle_findings(cfg, CYCLE_EDGES, base={"a+b": 1})] == [
        "a+b"
    ]


def test_smaller_or_equal_cycle_passes() -> None:
    cfg = _cycle_cfg(_cycle_module("a"), _cycle_module("b"))
    assert _cycle_findings(cfg, CYCLE_EDGES, base={"a+b": 3}) == []
    assert _cycle_findings(cfg, CYCLE_EDGES, base={"a+b": 2}) == []


def test_cycles_allowed_by_every_member_turns_into_a_note() -> None:
    cfg = _cycle_cfg(_cycle_module("a", "b"), _cycle_module("b", "a"))
    found = module_cycles(cfg, CYCLE_EDGES)
    assert found.counts == {}
    assert found.notes == ("module cycle a+b allowed by cycles_allowed: a -> b (a/x.py -> b/y.py); b -> a (b/y.py -> a/z.py)",)  # fmt: skip


def test_cycles_allowed_by_one_member_only_still_counts() -> None:
    cfg = _cycle_cfg(_cycle_module("a", "b"), _cycle_module("b"))
    assert module_cycles(cfg, CYCLE_EDGES).counts == {"a+b": 2}
