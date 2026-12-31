"""The API-break and dead-code gates, driven by recorded tool outputs."""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline, Entry
from agent_practice_sprawl.checks.contract_sources import (
    api_break_source,
    contract_drift_source,
    dead_code_source,
)
from agent_practice_sprawl.checks.details import section_severity
from agent_practice_sprawl.checks.extras import extra_findings
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.config.model import Architecture, Contracts, CppLibrary
from agent_practice_sprawl.contracts.check import CONTRACT_DRIFT, CONTRACT_NOTE_KEY
from agent_practice_sprawl.deadcode.python import (
    ARG_LIMIT,
    deptry_unused,
    targets,
    vulture_unused,
)
from agent_practice_sprawl.deadcode.scan import (
    DEAD_CODE,
    UNUSED_DEPENDENCY,
    knip_unused,
    machete_unused,
)
from agent_practice_sprawl.inspect.apibreaks import (
    API_BREAK,
    API_NOTE_KEY,
    griffe_breaks,
    semver_breaks,
)
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.records import Measurement, SourceResult
from conftest import FAKE_TOOL
from test_arch_leftovers import make_cfg as severity_cfg
from test_history import commit, make_cfg

if TYPE_CHECKING:
    from pathlib import Path

GRIFFE_OUT = (
    "src/pkg/__init__.py:1: f(b): Parameter was removed\n"
    "src/pkg/__init__.py:0: C.m: Public object was removed\n"
)
VULTURE_OUT = (
    "pkg/a.py:3: unused function 'old' (90% confidence)\n"
    "pkg/a.py:9: unused import 'os' (90% confidence)\n"
    "pkg/a.py:12: unreachable code after 'return' (100% confidence)\n"
    "tests/test_a.py:1: unused variable 'x' (100% confidence)\n"
)
KNIP_OUT = (
    '{"issues": [{"file": "dead.ts", "files": [{"name": "dead.ts"}]},'
    ' {"file": "package.json", "dependencies": [{"name": "left-pad"}],'
    ' "unlisted": [{"name": "lodash"}]},'
    ' {"file": "a.ts", "exports": [{"name": "x"}, {"name": "x"}]}]}'
)
DEPTRY_OUT = (
    '[{"error": {"code": "DEP002", "message": "m"}, "module": "requests",'
    ' "location": {"file": "pyproject.toml", "line": null, "column": null}},'
    ' {"error": {"code": "DEP001", "message": "m"}, "module": "pkg",'
    ' "location": {"file": "src/a.py", "line": 1, "column": 1}}]'
)
SEMVER_OUT = (
    "--- failure function_missing: pub fn removed or renamed ---\n\n"
    "Failed in:\n  function crate_x::run, previously in file src/lib.rs:3\n\n"
)


def cfg_with(*packages: str) -> Config:
    return replace(make_cfg(), architecture=Architecture(public_packages=packages))


def fake(
    monkeypatch: pytest.MonkeyPatch, env: str, tmp_path: Path, text: str, code: int
) -> None:
    out = tmp_path / f"{env}.out"
    out.write_text(text, encoding="utf-8")
    monkeypatch.setenv(f"AGENT_PRACTICE_SPRAWL_{env}", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(out))
    monkeypatch.setenv("FAKE_TOOL_EXIT", str(code))


def repo(tmp_path: Path, branch: str = "master") -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", "-b", branch], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
    commit(root, {"src/pkg/__init__.py": "def f(a, b): ...\n"}, "one")
    return root


def git_text(root: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, check=True)
    return done.stdout.decode().strip()


def shared(files: list[str], tests: list[str] | None = None) -> SharedInputs:
    return SharedInputs(files=files, test_files=tests or [])


def test_griffe_break_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = repo(tmp_path)
    fake(monkeypatch, "GRIFFE", tmp_path, GRIFFE_OUT, 1)
    cfg = cfg_with("pkg")
    found = api_break_source(root, cfg, shared([]))
    assert isinstance(found, SourceResult)
    assert found.counts == {
        API_BREAK: {
            "pkg::f(b): Parameter was removed": 1,
            "pkg::C.m: Public object was removed": 1,
        }
    }
    assert section_severity(API_BREAK, cfg) == "fail"
    assert section_severity(DEAD_CODE, cfg) == "fail"
    assert griffe_breaks("pkg", "garbage\n") == {}


def test_failing_griffe_is_unavailable_not_a_break(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repo(tmp_path)
    fake(monkeypatch, "GRIFFE", tmp_path, "ImportError: no module\n", 1)
    found = api_break_source(root, cfg_with("pkg"), shared([]))
    assert isinstance(found, ToolResult)
    assert not found.ok
    assert "ImportError" in found.error


def gate_failures(result: object) -> list[str]:
    """The kind of each failure that no baseline can accept away."""
    assert isinstance(result, SourceResult)
    m = Measurement({}, {}, result.extra, {}, {}, {})
    return [f.kind for f in extra_findings(m) if f.severity == "fail"]


def test_a_gate_with_no_default_branch_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repo(tmp_path, branch="trunk")
    fake(monkeypatch, "GRIFFE", tmp_path, GRIFFE_OUT, 1)
    for cfg in (cfg_with("pkg"), replace(cfg_with("pkg"), base="trunk")):
        found = api_break_source(root, cfg, shared([]))
        assert isinstance(found, SourceResult)
        assert found.skipped == (API_BREAK,)
        assert gate_failures(found) == [API_BREAK]
        typed = replace(cfg, contracts=Contracts(ts_packages=("web",)))
        drift = contract_drift_source(root, typed, shared([]))
        assert gate_failures(drift) == ["contract-drift"]
    assert gate_failures(api_break_source(root, cfg_with(), shared([]))) == []


@pytest.mark.parametrize("base", ["HEAD", "nosuch", "main"])
def test_the_configured_base_does_not_move_the_api_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, base: str
) -> None:
    root = repo(tmp_path)
    start = git_text(root, "rev-parse", "HEAD")
    subprocess.run(["git", "switch", "-q", "-c", "work"], cwd=root, check=True)
    commit(root, {"src/pkg/__init__.py": "x = 1\n"}, "two")
    seen = tmp_path / "args"
    script = tmp_path / "griffe"
    script.write_text(f'#!/bin/sh\necho "$@" > {seen}\n', encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_GRIFFE", str(script))
    found = api_break_source(root, replace(cfg_with("pkg"), base=base), shared([]))
    assert gate_failures(found) == []
    assert f"--against {start}" in seen.read_text(encoding="utf-8")


def test_rust_break_only_with_the_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repo(tmp_path)
    commit(root, {"c/Cargo.toml": '[package]\nname = "crate_x"\n'}, "crate")
    monkeypatch.setattr("agent_practice_sprawl.readers.tools.which", lambda _name: None)
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_SEMVER_CHECKS", raising=False)
    quiet = api_break_source(root, cfg_with("crate_x"), shared([]))
    assert isinstance(quiet, SourceResult)
    assert quiet.counts == {API_BREAK: {}}
    fake(monkeypatch, "SEMVER_CHECKS", tmp_path, SEMVER_OUT, 1)
    found = api_break_source(root, cfg_with("crate_x"), shared([]))
    assert isinstance(found, SourceResult)
    assert found.counts == {
        API_BREAK: {"crate_x::function_missing: function crate_x::run": 1}
    }


def test_required_crate_without_semver_checks_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repo(tmp_path)
    commit(root, {"c/Cargo.toml": '[package]\nname = "crate_x"\n'}, "crate")
    monkeypatch.setattr("agent_practice_sprawl.readers.tools.which", lambda _name: None)
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_SEMVER_CHECKS", raising=False)
    cfg = replace(cfg_with("crate_x"), contracts=Contracts(rust_required=("crate_x",)))
    found = api_break_source(root, cfg, shared([]))
    assert isinstance(found, ToolResult)
    assert "crate_x" in found.error
    assert "cargo-semver-checks" in found.error


def test_knip_counts_ratchet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = repo(tmp_path)
    (root / "package.json").write_text("{}", encoding="utf-8")
    fake(monkeypatch, "KNIP", tmp_path, KNIP_OUT, 1)
    found = dead_code_source(root, cfg_with(), shared([]))
    assert isinstance(found, SourceResult)
    assert found.counts == {
        DEAD_CODE: {"dead.ts::<file>": 1, "a.ts::x": 2},
        UNUSED_DEPENDENCY: {"package.json::left-pad": 1},
    }


def test_knip_excludes_vendored_dead_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repo(tmp_path)
    (root / "package.json").write_text("{}", encoding="utf-8")
    cfg = parse_config(
        '[growth]\nvendor = ["tools/oxlint/anti-slop/**", "web/public/stt/needle-*/**"]'
    )
    report = (
        '{"issues": ['
        '{"file": "tools/oxlint/anti-slop/shared/dictionary-types.ts",'
        ' "types": [{"name": "WideningTargetKind"}],'
        ' "exports": [{"name": "isPopulatedObjectExpression"}]},'
        ' {"file": "web/public/stt/needle-3-93e88ede/needle.js",'
        ' "files": [{"name": "web/public/stt/needle-3-93e88ede/needle.js"}]},'
        ' {"file": "web/public/stt/player.js", "exports": [{"name": "play"}]},'
        ' {"file": "package.json", "dependencies": [{"name": "left-pad"}]}]}'
    )
    fake(monkeypatch, "KNIP", tmp_path, report, 1)

    found = dead_code_source(root, cfg, shared(["web/public/stt/player.js"]))

    assert isinstance(found, SourceResult)
    assert found.counts == {
        DEAD_CODE: {"web/public/stt/player.js::play": 1},
        UNUSED_DEPENDENCY: {"package.json::left-pad": 1},
    }


def test_absent_tool_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repo(tmp_path)
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_VULTURE", str(tmp_path / "no-such-vulture")
    )
    found = dead_code_source(root, cfg_with(), shared(["pkg/a.py"]))
    assert isinstance(found, ToolResult)
    assert not found.ok
    assert "not found" in found.error


def test_vulture_counts_source_files_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repo(tmp_path)
    fake(monkeypatch, "VULTURE", tmp_path, VULTURE_OUT, 3)
    found = dead_code_source(
        root, cfg_with(), shared(["pkg/a.py"], ["tests/test_a.py"])
    )
    assert isinstance(found, SourceResult)
    assert found.counts == {
        DEAD_CODE: {"pkg/a.py::old": 1, "pkg/a.py::os": 1, "pkg/a.py::unreachable": 1},
        UNUSED_DEPENDENCY: {},
    }
    assert vulture_unused(VULTURE_OUT, {"pkg/a.py"})["pkg/a.py::old"] == 1


def test_parsers_read_recorded_outputs() -> None:
    assert deptry_unused(DEPTRY_OUT) == {"pyproject.toml::requests": 1}
    assert knip_unused(KNIP_OUT)[DEAD_CODE]["a.ts::x"] == 2
    assert semver_breaks("c", SEMVER_OUT) == {
        "c::function_missing: function crate_x::run": 1
    }


def stored(section: str, **entries: int) -> Baseline:
    return Baseline(sections={section: {k: Entry(v) for k, v in entries.items()}})


def shared_with(baseline: Baseline) -> SharedInputs:
    return SharedInputs(files=[], test_files=[], baseline=baseline)


def test_new_package_is_skipped_with_a_note_not_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repo(tmp_path)
    (root / "src" / "fresh").mkdir()
    (root / "src" / "fresh" / "__init__.py").write_text("x = 1\n", encoding="utf-8")
    fake(monkeypatch, "GRIFFE", tmp_path, GRIFFE_OUT, 1)
    found = api_break_source(root, cfg_with("pkg", "fresh"), shared([]))
    assert isinstance(found, SourceResult)
    assert found.skipped == ()
    assert set(found.counts[API_BREAK]) == {
        "pkg::f(b): Parameter was removed",
        "pkg::C.m: Public object was removed",
    }
    assert found.extra[API_NOTE_KEY] == (
        "api-break skipped for fresh: new since merge-base"
    )


def test_unknown_public_package_is_unavailable_and_named(
    tmp_path: Path,
) -> None:
    found = api_break_source(repo(tmp_path), cfg_with("nowhere"), shared([]))
    assert isinstance(found, ToolResult)
    assert "nowhere" in found.error


def test_absent_machete_keeps_stored_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repo(tmp_path)
    commit(root, {"Cargo.toml": '[package]\nname = "c"\n'}, "cargo")
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_MACHETE", raising=False)
    base = stored(UNUSED_DEPENDENCY, **{"Cargo.toml::bar": 1, "a.py::x": 1})
    found = dead_code_source(root, cfg_with(), shared_with(base))
    assert isinstance(found, SourceResult)
    assert found.counts == {DEAD_CODE: {}, UNUSED_DEPENDENCY: {"Cargo.toml::bar": 1}}


def test_absent_semver_keeps_stored_crate_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repo(tmp_path)
    commit(root, {"c/Cargo.toml": '[package]\nname = "crate_x"\n'}, "crate")
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_SEMVER_CHECKS", raising=False)
    base = stored(API_BREAK, **{"crate_x::lint: item": 1, "pkg::other": 1})
    found = api_break_source(root, cfg_with("crate_x"), shared_with(base))
    assert isinstance(found, SourceResult)
    assert found.counts == {API_BREAK: {"crate_x::lint: item": 1}}


def test_wrong_shape_json_fails_not_zero() -> None:
    no_file = '[{"error": {"code": "DEP002"}, "module": "m", "location": {}}]'
    for text in (
        "{}",
        '"x"',
        '[{"error": 1}]',
        '[{"error": {"code": "DEP002"}}]',
        no_file,
    ):
        with pytest.raises(ValueError, match="deptry"):
            deptry_unused(text)
    assert deptry_unused("[]") == {}
    for text in ("{}", "[]", '"x"', '{"issues": 1}', '{"issues": [1]}'):
        with pytest.raises(ValueError, match="knip"):
            knip_unused(text)
    assert knip_unused('{"issues": []}') == {DEAD_CODE: {}, UNUSED_DEPENDENCY: {}}


def test_wrong_shape_from_the_tool_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = repo(tmp_path)
    (root / "package.json").write_text("{}", encoding="utf-8")
    fake(monkeypatch, "KNIP", tmp_path, "{}", 0)
    found = dead_code_source(root, cfg_with(), shared([]))
    assert isinstance(found, ToolResult)
    assert "knip" in found.error


def test_dead_code_count_going_up_fails() -> None:
    m = Measurement(
        module_lines={},
        counts={DEAD_CODE: {"a.py::x": 2}},
        extra={},
        large_files={},
        unavailable={},
        sections_by_source={"dead-code": (DEAD_CODE,)},
    )
    findings = compare(m, stored(DEAD_CODE, **{"a.py::x": 1}), severity_cfg())
    assert [(f.kind, f.severity) for f in findings if f.kind == DEAD_CODE] == [
        (DEAD_CODE, "fail")
    ]


def test_many_files_are_passed_as_folders() -> None:
    files = [f"deep/dir/m{n}.py" for n in range(ARG_LIMIT // 10)] + ["top.py"]
    assert targets(files) == ["deep/dir", "top.py"]
    assert targets(["a/b.py"]) == ["a/b.py"]


def test_machete_names_the_manifest() -> None:
    text = "found:\nfoo -- ./Cargo.toml:\n\tbar\nbaz -- ./c/Cargo.toml:\n\tqux\nDone!\n"
    assert machete_unused(text) == {"Cargo.toml::bar": 1, "c/Cargo.toml::qux": 1}


def test_deptry_finds_go_to_unused_dependency_and_only_warn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ruling 3b-L: deptry under uvx cannot see installed packages, so it warns."""
    root = repo(tmp_path)
    (root / "pyproject.toml").write_text(
        '[project]\nname = "x"\ndependencies = ["requests"]\n', encoding="utf-8"
    )
    out = tmp_path / "deptry.json"
    out.write_text(DEPTRY_OUT, encoding="utf-8")
    report = tmp_path / "report.py"
    report.write_text(
        "import shutil, sys\n"
        f"shutil.copy({str(out)!r}, sys.argv[sys.argv.index('--json-output') + 1])\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_VULTURE", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(tmp_path / "empty"))
    (tmp_path / "empty").write_text("", encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_DEPTRY", f"{sys.executable} {report}")
    found = dead_code_source(root, cfg_with(), shared(["pkg/a.py"]))
    assert isinstance(found, SourceResult)
    assert found.counts == {
        DEAD_CODE: {},
        UNUSED_DEPENDENCY: {"pyproject.toml::requests": 1},
    }
    assert section_severity(UNUSED_DEPENDENCY, cfg_with()) == "warn"
    m = Measurement(
        module_lines={},
        counts=found.counts,
        extra={},
        large_files={},
        unavailable={},
        sections_by_source={"dead-code": (DEAD_CODE, UNUSED_DEPENDENCY)},
    )
    findings = compare(m, Baseline(sections={}), severity_cfg())
    assert [(f.kind, f.identity, f.severity) for f in findings] == [
        (UNUSED_DEPENDENCY, "pyproject.toml::requests", "warn")
    ]


def test_contract_drift_source_writes_a_dump_and_carries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    (root / "build").mkdir(parents=True)
    (root / "build" / "libengine.so").write_bytes(b"\x7fELF")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ABIDW", f"{sys.executable} -c print(1)")
    lib = CppLibrary("engine", "build/libengine.so", ("include",))
    cfg = replace(make_cfg(), contracts=Contracts(cpp_libraries=(lib,)))
    stored = Baseline(
        sections={CONTRACT_DRIFT: {"engine::f(): incompatible": Entry(1)}}
    )
    inputs = SharedInputs(files=[], test_files=[], baseline=stored)
    found = contract_drift_source(root, cfg, inputs)
    assert isinstance(found, SourceResult)
    assert found.counts == {CONTRACT_DRIFT: {"engine::f(): incompatible": 1}}
    assert "engine.abi" in str(found.extra[CONTRACT_NOTE_KEY])
    assert section_severity(CONTRACT_DRIFT, cfg) == "warn"
    assert contract_drift_source(root, make_cfg(), shared([])) == SourceResult(
        counts={CONTRACT_DRIFT: {}}, extra={}
    )
