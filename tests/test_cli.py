from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from agent_practice_sprawl.baseline import (
    Baseline,
    Entry,
    load_baseline,
    save_baseline,
)
from agent_practice_sprawl.checks import (
    code_sources,
    measurement as measure_module,
)
from agent_practice_sprawl.checks.model import (
    SharedInputs,
    Source,
)
from agent_practice_sprawl.checks.registry import REGISTRY
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.commands import common
from agent_practice_sprawl.commands.report import render_text
from agent_practice_sprawl.config import load_config, residual_pair_id
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.readers.graph import FileEdge, edge_id
from agent_practice_sprawl.readers.launching import platform_argv
from agent_practice_sprawl.readers.tools import run_tool
from agent_practice_sprawl.records import Measurement, SourceResult
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from collections.abc import Callable

    from agent_practice_sprawl.config import Config

PLUGIN = Path(__file__).resolve().parents[1]
FAKE_TOOL = f"{sys.executable} {PLUGIN / 'tests' / 'fixtures' / 'fake_tool.py'}"
REASON = "the owner agreed this stays for now"
FAST_SOURCES = {
    "adr-trace",
    "architecture",
    "astgrep",
    "boundaries",
    "charters",
    "deprecations",
    "exceptions",
    "folder-sprawl",
    "graph",
    "jscpd",
    "lines",
    "literals",
    "lizard",
    "module-cohesion",
    "module-cycles",
    "module-fan",
    "module-shallow",
    "module-weight",
    "private-access",
    "repo-checks",
    "schema-coexistence",
    "reuse",
    "scope",
    "smells-python",
    "smells-astgrep",
    "smells-functions",
    "toctou",
    "structure",
    "writes",
}
type GitRepo = Callable[[dict[str, str]], Path]


def lizard_row(path: str, name: str, ccn: int) -> str:
    return (
        f'10,{ccn},50,1,10,"{name}@1-10@{path}","{path}","{name}","{name}( x )",1,10\n'
    )


@pytest.fixture
def repo(git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repo with fake lizard and jscpd; grimp and depcruise never run in it."""
    root = git_repo(
        {"src/a.py": "x = 1\n" * 10, "top.py": "y = 2\n" * 3, "AGENTS.md": "# a\n"}
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(tmp_path / "lizard.csv"))
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_REPORT", str(tmp_path / "jscpd.json"))
    (tmp_path / "jscpd.json").write_text('{"duplicates": []}', encoding="utf-8")
    for name in ("GRIMP", "DEPCRUISE"):
        monkeypatch.setenv(f"AGENT_PRACTICE_SPRAWL_{name}", "/nonexistent")
    # ``true`` prints nothing and exits 0: ast-grep finds no matches.
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", "true")
    set_functions(tmp_path)
    return root


def set_functions(tmp_path: Path, **ccns: int) -> None:
    rows = "".join(lizard_row("src/a.py", n, c) for n, c in ccns.items())
    (tmp_path / "lizard.csv").write_text(rows, encoding="utf-8")


def go(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def enforce(root: Path) -> None:
    path = root / "agent-practice-sprawl.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace('"observe"', '"enforce"'),
        encoding="utf-8",
    )


def test_version_matches_the_checkout_file(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = go(capsys, "--version")
    assert code == 0
    assert err == ""
    assert (
        out.strip()
        == f"agent-practice-sprawl {(PLUGIN / 'VERSION').read_text(encoding='utf-8').strip()}"
    )


@pytest.mark.parametrize(
    ("previous", "state", "command"),
    [
        ("sprawl.toml", ".sprawl", "check"),
        ("growth.toml", ".growth", "measure"),
        ("agentic-sprawl.toml", ".agentic-sprawl", "init"),
        ("sprawl.toml", ".sprawl", "init"),
    ],
)
def test_an_earlier_config_asks_for_a_rename(
    repo: Path,
    previous: str,
    state: str,
    command: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (repo / previous).write_text('[growth]\nmode = "observe"\n', encoding="utf-8")
    code, _, err = go(capsys, command, "--root", str(repo))
    assert code == 2
    assert f"{previous} in {repo} is an earlier release's config" in err
    assert (
        f"rename it to agent-practice-sprawl.toml and {state} to .agent-practice-sprawl"
        in err
    )
    assert "Do not run init" in err
    assert not (repo / "agent-practice-sprawl.toml").exists()
    assert not (repo / ".agent-practice-sprawl").exists()
    with pytest.raises(ConfigError, match="earlier release's config"):
        load_config(repo)


def test_enforce_regression_exits_1(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    enforce(repo)
    set_functions(tmp_path, f=20)
    code, out, _ = go(capsys, "check", "--root", str(repo))
    assert code == 1
    assert "FAIL functions src/a.py::f: cyclomatic 20 (baseline none, limit 15)" in out
    assert out.splitlines()[-1].startswith("1 fail, ")
    assert out.splitlines()[-1].endswith("(enforce: blocking)")


def test_observe_regression_exits_0_and_prints_fail(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    set_functions(tmp_path, f=20)
    code, out, _ = go(capsys, "check", "--root", str(repo))
    assert code == 0
    assert "FAIL functions src/a.py::f" in out
    assert "(observe: not blocking)" in out.splitlines()[-1]


def test_update_never_raises(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    set_functions(tmp_path, f=20)
    go(capsys, "init", "--root", str(repo))
    enforce(repo)
    set_functions(tmp_path, f=25)
    code, _, _ = go(capsys, "update", "--root", str(repo))
    assert code == 0
    assert load_baseline(repo).sections["functions"]["src/a.py::f"].value == 20
    code, out, _ = go(capsys, "check", "--root", str(repo))
    assert code == 1
    assert "FAIL functions src/a.py::f" in out


def test_check_is_readonly_by_default(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    set_functions(tmp_path, f=20)
    go(capsys, "init", "--root", str(repo))
    set_functions(tmp_path, f=16)
    code, _, _ = go(capsys, "check", "--root", str(repo))
    assert code == 0
    assert load_baseline(repo).sections["functions"]["src/a.py::f"].value == 20


def test_check_update_tightens_baseline_after_improvement(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    set_functions(tmp_path, f=20)
    go(capsys, "init", "--root", str(repo))
    set_functions(tmp_path, f=16)
    code, _, _ = go(capsys, "check", "--update", "--root", str(repo))
    assert code == 0
    assert load_baseline(repo).sections["functions"]["src/a.py::f"].value == 16


def test_update_command_tightens_baseline_after_improvement(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    set_functions(tmp_path, f=20)
    go(capsys, "init", "--root", str(repo))
    set_functions(tmp_path, f=16)
    code, out, _ = go(capsys, "update", "--root", str(repo))
    assert code == 0
    assert "baseline tightened" in out
    assert load_baseline(repo).sections["functions"]["src/a.py::f"].value == 16


def test_no_update_leaves_baseline(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    set_functions(tmp_path, f=20)
    go(capsys, "init", "--root", str(repo))
    set_functions(tmp_path, f=16)
    code, _, _ = go(capsys, "check", "--no-update", "--root", str(repo))
    assert code == 0
    assert load_baseline(repo).sections["functions"]["src/a.py::f"].value == 20


def test_check_rejects_update_and_no_update_together(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    code, _, err = go(capsys, "check", "--update", "--no-update", "--root", str(repo))
    assert code == 2
    assert "not allowed with argument" in err


def test_accept_records_reason_in_baseline(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    enforce(repo)
    set_functions(tmp_path, f=20)
    code, out, _ = go(
        capsys,
        "accept",
        "functions",
        "src/a.py::f",
        "--reason",
        REASON,
        "--root",
        str(repo),
    )
    assert code == 0
    assert REASON in out
    entry = load_baseline(repo).sections["functions"]["src/a.py::f"]
    assert (entry.value, entry.reason) == (20, REASON)
    assert entry.accepted is not None
    code, _, _ = go(capsys, "check", "--root", str(repo))
    assert code == 0


def test_accept_rejects_short_reason(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    set_functions(tmp_path, f=20)
    code, _, err = go(
        capsys, "accept", "functions", "src/a.py::f", "--reason", "too short",
        "--root", str(repo),
    )  # fmt: skip
    assert code == 2
    assert "5 words" in err


@pytest.mark.parametrize("second_exists", [True, False])
def test_accept_edges_measures_once_and_saves_only_a_valid_batch(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    *,
    second_exists: bool,
) -> None:
    first = "app -> core : core/a.py"
    second = "app -> core : core/b.py"
    (repo / "agent-practice-sprawl.toml").write_text("[growth]\n", encoding="utf-8")
    before = load_baseline(repo)
    counts = {first: 1}
    if second_exists:
        counts[second] = 1
    calls = 0

    def measured(
        _root: Path, _cfg: Config, *, full: bool, baseline: object, **_options: object
    ) -> Measurement:
        nonlocal calls
        calls += 1
        assert full
        assert baseline == before
        return Measurement({}, {"edges": counts}, {}, {}, {}, {})

    monkeypatch.setattr(common, "measure", measured)
    code, out, err = go(
        capsys,
        "accept",
        "edges",
        first,
        second,
        "--reason",
        REASON,
        "--root",
        str(repo),
    )
    assert code == (0 if second_exists else 2), err
    assert calls == 1
    after = load_baseline(repo)
    if second_exists:
        recorded = after.sections["edges"]
        assert {
            name: (entry.value, entry.reason) for name, entry in recorded.items()
        } == {
            first: (1, REASON),
            second: (1, REASON),
        }
        assert all(entry.accepted is not None for entry in recorded.values())
        assert f"accepted edges {first}" in out
        assert f"accepted edges {second}" in out
    else:
        assert f"edges/{second} is not in the current measurement" in err
        assert after == before


def test_json_format_parses(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    set_functions(tmp_path, f=20)
    code, out, _ = go(capsys, "check", "--format", "json", "--root", str(repo))
    assert code == 0
    data = json.loads(out)
    assert set(data) == {"findings", "measurement"}
    kinds = {(f["kind"], f["severity"]) for f in data["findings"]}
    assert ("functions", "fail") in kinds
    assert data["measurement"]["counts"]["functions"] == {"src/a.py::f": 20}


def test_measure_json_does_not_touch_baseline(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    before = (repo / ".agent-practice-sprawl" / "baseline.json").read_bytes()
    set_functions(tmp_path, f=20)
    code, out, _ = go(capsys, "measure", "--json", "--root", str(repo))
    assert code == 0
    assert json.loads(out)["counts"]["functions"] == {"src/a.py::f": 20}
    assert (repo / ".agent-practice-sprawl" / "baseline.json").read_bytes() == before


def test_check_verbose_prints_each_sources_runtime(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", "/nonexistent")
    code, out, _ = go(capsys, "check", "--verbose", "--root", str(repo))
    assert code == 0
    lines = [line for line in out.splitlines() if line.startswith("source ")]
    assert [line.split(":")[0] for line in lines] == [
        "source adr-trace",
        "source architecture",
        "source astgrep",
        "source boundaries",
        "source charters",
        "source deprecations",
        "source exceptions",
        "source folder-sprawl",
        "source graph",
        "source jscpd",
        "source lines",
        "source literals",
        "source lizard",
        "source module-cohesion",
        "source module-cycles",
        "source module-fan",
        "source module-shallow",
        "source module-weight",
        "source private-access",
        "source repo-checks",
        "source reuse",
        "source schema-coexistence",
        "source scope",
        "source smells-astgrep",
        "source smells-functions",
        "source smells-python",
        "source structure",
        "source toctou",
        "source writes",
    ]
    # The smell producers need lizard for the enclosing function of each place.
    assert lines[-3].endswith("(unavailable: needs lizard)")
    assert re.fullmatch(r"source jscpd: \d+\.\d\d s \(ok\)", lines[9])
    assert re.fullmatch(r"source graph: \d+\.\d\d s \(ok\)", lines[8])
    assert re.fullmatch(r"source lizard: \d+\.\d\d s \(unavailable: .+\)", lines[12])
    assert out.index("fail, ") < out.index("source adr-trace")


def test_check_without_verbose_prints_no_runtimes(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    _, out, _ = go(capsys, "check", "--root", str(repo))
    assert "source " not in out


def test_check_json_includes_runtimes_even_with_verbose(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    _, out, _ = go(
        capsys, "check", "--format", "json", "--verbose", "--root", str(repo)
    )
    runtimes = json.loads(out)["measurement"]["runtimes"]
    assert set(runtimes) == FAST_SOURCES


def test_check_passes_the_budget_to_sources(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "agent-practice-sprawl.toml").write_text(
        '[growth]\n[[module]]\nname = "src"\npaths = ["src/**"]\n'
        'budget_lines = 100\nreason = "fixture"\nowns = "Fixture code."\n'
        "may_import = []\n",
        encoding="utf-8",
    )
    save_baseline(repo, Baseline(sections={"boundary-edges": {}}))
    run_sources = Mock(wraps=measure_module.run_sources)
    monkeypatch.setattr(measure_module, "run_sources", run_sources)
    command = (
        "check",
        "--root",
        str(repo),
        "--no-update",
        "--strict",
        "--format",
        "json",
    )

    assert go(capsys, *command)[0] == 0
    assert run_sources.call_args.args[3] == measure_module.DEFAULT_BUDGET_S

    code, out, _ = go(capsys, *command, "--budget-seconds", "60.5")
    assert code == 0
    assert run_sources.call_args.args[3] == 60.5
    measurement = json.loads(out)["measurement"]
    assert "boundary-edges" in measurement["counts"]
    assert "boundary-edges" in measurement["sections_by_source"]["boundaries"]


def test_measure_json_includes_runtimes(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    _, out, _ = go(capsys, "measure", "--json", "--root", str(repo))
    assert set(json.loads(out)["runtimes"]) == FAST_SOURCES


def test_full_flag_runs_full_sources(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def run(_root: Path, _cfg: Config, _shared: SharedInputs) -> SourceResult:
        return SourceResult(counts={"smells": {"a.py::x": 1}}, extra={})

    full = Source("smells", "full", run, ("smells",))
    monkeypatch.setattr(measure_module, "REGISTRY", [*REGISTRY, full])
    go(capsys, "init", "--root", str(repo))
    _, out, _ = go(capsys, "measure", "--json", "--root", str(repo))
    assert "smells" not in json.loads(out)["counts"]
    _, out, _ = go(capsys, "check", "--full", "--format", "json", "--root", str(repo))
    assert json.loads(out)["measurement"]["counts"]["smells"] == {"a.py::x": 1}


@pytest.mark.parametrize("command", ["check", "update", "measure"])
def test_missing_config_exits_2(
    repo: Path, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    code, _, err = go(capsys, command, "--root", str(repo))
    assert code == 2
    assert "agent-practice-sprawl init" in err
    assert err.count("\n") == 1


def test_not_a_git_repo_exits_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bare = tmp_path / "plain"
    bare.mkdir()
    (bare / "agent-practice-sprawl.toml").write_text("[growth]\n", encoding="utf-8")
    code, _, err = go(capsys, "check", "--root", str(bare))
    assert code == 2
    assert "Traceback" not in err


def test_usage_error_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = go(capsys, "frobnicate")
    assert code == 2
    assert "Traceback" not in err


def test_render_text_summary_lines() -> None:
    fail = Finding("functions", "a.py::f", "cyclomatic 20", "fail")
    warn = Finding("large-file", "b.py", "900 lines", "warn")
    text = render_text([fail, warn], "observe")
    assert text.splitlines() == [
        "FAIL functions a.py::f: cyclomatic 20",
        "WARN large-file b.py: 900 lines",
        "1 fail, 1 warn (observe: not blocking)",
    ]
    assert render_text([warn], "enforce").endswith("0 fail, 1 warn (enforce)")
    assert render_text([fail], "enforce").endswith("(enforce: blocking)")


@pytest.mark.skipif(
    os.name != "posix", reason="the plugin shim is a POSIX shell script"
)
def test_shim_is_executable_and_runs_isolated(repo: Path) -> None:
    shim = PLUGIN / "scripts" / "agent-practice-sprawl"
    assert shim.stat().st_mode & stat.S_IXUSR
    done = subprocess.run(
        [str(shim), "init", "--root", str(repo)],
        capture_output=True,
        text=True,
        check=False,
        env=os.environ,
    )
    assert done.returncode == 0, done.stderr
    assert "agent-practice-sprawl check {{ARGS}}" in done.stdout
    assert str(shim) not in done.stdout


def test_strict_with_unavailable_source_exits_1_and_names_it(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", "false")
    code, out, err = go(capsys, "check", "--root", str(repo), "--strict")
    assert code == 1
    assert "strict: sources unavailable: lizard (" in err
    assert "tool-unavailable" in out
    assert "(observe: not blocking)" in out.splitlines()[-1]


def test_strict_with_all_sources_ok_behaves_normally(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    code, out, err = go(capsys, "check", "--root", str(repo), "--strict")
    assert code == 0
    assert err == ""
    assert "tool-unavailable" not in out


def test_without_strict_unavailable_source_is_unchanged(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    go(capsys, "init", "--root", str(repo))
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", "false")
    code, out, err = go(capsys, "check", "--root", str(repo))
    assert code == 0
    assert err == ""
    assert "tool-unavailable" in out


def append_config(root: Path, text: str) -> None:
    path = root / "agent-practice-sprawl.toml"
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def test_check_reports_diff_size_finding(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert go(capsys, "init", "--root", str(repo))[0] == 0
    (repo / "big.txt").write_text("x\n" * 450, encoding="utf-8")
    # Measured from HEAD itself: big.txt and agent-practice-sprawl.toml are untracked, .agent-practice-sprawl/ is not counted.
    path = repo / "agent-practice-sprawl.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "[growth]\n", '[growth]\nbase = "HEAD"\n', 1
        ),
        encoding="utf-8",
    )
    code, out, _ = go(capsys, "check", "--root", str(repo), "--no-update")
    assert code == 0
    assert re.search(r"WARN diff-size branch: 4\d\d changed lines in 2 files", out)


def test_check_notes_when_diff_size_is_skipped(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert go(capsys, "init", "--root", str(repo))[0] == 0
    path = repo / "agent-practice-sprawl.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "[growth]\n", '[growth]\nbase = "no-such-branch"\n', 1
        ),
        encoding="utf-8",
    )
    _, out, _ = go(capsys, "check", "--root", str(repo), "--no-update")
    assert "INFO diff size check skipped" in out
    assert "diff-size" not in out


def test_check_never_runs_a_perf_command(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    marker = repo.parent / "perf-ran.marker"
    tool = repo.parent / "perf_tool.py"
    tool.write_text(
        "#!/usr/bin/env python3\n"
        f"open({str(marker)!r}, 'w').close()\nprint('{{\"a\": 1}}')\n",
        encoding="utf-8",
        newline="\n",
    )
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    assert go(capsys, "init", "--root", str(repo))[0] == 0
    append_config(
        repo,
        f'\n[[perf]]\nname = "p"\nkind = "count"\ncommand = [{json.dumps(str(tool))}]\nreason = "r"\n',
    )
    for command in ("check", "update"):
        assert go(capsys, command, "--root", str(repo))[0] in (0, 1)
    assert not marker.exists()
    assert go(capsys, "perf", "--root", str(repo))[0] == 0
    assert marker.exists()


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")


@pytest.mark.usefixtures("windows")
def test_windows_argv_runs_a_python_shebang(tmp_path: Path) -> None:
    script = tmp_path / "tool"
    script.write_text(f"#!{sys.executable}\n", encoding="utf-8")
    assert platform_argv([str(script), "a"]) == [sys.executable, str(script), "a"]


@pytest.mark.usefixtures("windows")
def test_windows_argv_runs_env_python(tmp_path: Path) -> None:
    script = tmp_path / "tool"
    script.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    assert platform_argv([str(script)]) == [sys.executable, str(script)]


@pytest.mark.usefixtures("windows")
def test_windows_argv_keeps_flags_after_env(tmp_path: Path) -> None:
    script = tmp_path / "tool"
    script.write_text("#!/usr/bin/env -S python3 -u\n", encoding="utf-8")
    assert platform_argv([str(script)]) == [sys.executable, "-u", str(script)]


@pytest.mark.usefixtures("windows")
def test_windows_argv_finds_an_extensionless_shell_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    shell = bindir / "sh"
    shell.write_text("", encoding="utf-8")
    script = bindir / "valgrind"
    script.write_text(f"#!{shell}\n", encoding="utf-8")
    monkeypatch.setenv("PATH", str(bindir))
    assert platform_argv(["valgrind", "--tool=callgrind"]) == [
        str(shell),
        str(script),
        "--tool=callgrind",
    ]


@pytest.mark.usefixtures("windows")
def test_windows_argv_leaves_a_bare_exe_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "")
    assert platform_argv(["git", "status"]) == ["git", "status"]


@pytest.mark.usefixtures("windows")
@pytest.mark.parametrize(
    ("override", "command"),
    [
        (
            r"C:\Tools\python.exe C:\Tools\lizard.py",
            [r"C:\Tools\python.exe", r"C:\Tools\lizard.py"],
        ),
        (
            r'"C:\Program Files\python.exe" "C:\Tools\lizard.py"',
            [r"C:\Program Files\python.exe", r"C:\Tools\lizard.py"],
        ),
        (r'tool --flag="value"', ["tool", '--flag="value"']),
    ],
)
def test_launcher_keeps_backslashes_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, override: str, command: list[str]
) -> None:
    run = Mock(return_value=subprocess.CompletedProcess([], 0, b"", b""))
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", override)
    assert run_tool("AGENT_PRACTICE_SPRAWL_LIZARD", ("lizard",), [], tmp_path, 5).ok
    assert run.call_args.args == (command,)


@pytest.mark.parametrize("suffix", ["py", "ts"])
def test_declared_import_cleanup_and_cli_entry_points(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    suffix: str,
) -> None:
    src, dst = f"src/a/main.{suffix}", f"src/b/api.{suffix}"
    identity = edge_id("a", "b", dst)
    config = """[growth]
mode = "enforce"

[[module]]
name = "a"
paths = ["src/a/**"]
budget_lines = 100
reason = "r"
may_import = ["b"]

[[module]]
name = "b"
paths = ["src/b/**"]
budget_lines = 100
reason = "r"
consumers = ["a"]
public = ["src/b/api.*"]
"""
    exception = f"""
[[exception]]
edge = "{identity}"
reason = "the old charter used an exception"
since = 2020-01-01
expires = 2020-02-01
"""
    config_name = "agent-practice-sprawl.toml"
    root = git_repo({config_name: config + exception, src: "import b.api\n", dst: ""})
    expired = Entry(1, REASON, "2020-01-01", "2020-02-01")
    residual = residual_pair_id("a", "b")
    saved = Baseline(
        graph_rule=0,
        sections={
            "edges": {identity: expired},
            "exceptions": {identity: expired},
            "boundary-edges": {"a->b": expired},
            "boundary-edges-full": {residual: Entry(1)},
        },
    )
    save_baseline(root, saved)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-qm", "legacy baseline"], cwd=root, check=True)
    tool = "python_file_edges" if suffix == "py" else "ts_file_edges"
    monkeypatch.setattr(code_sources, tool, lambda *_, **__: [FileEdge(src, dst)])
    selected = {"graph", "exceptions", "astgrep", "boundaries"}
    monkeypatch.setattr(
        measure_module, "REGISTRY", [s for s in REGISTRY if s.name in selected]
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", "true")

    code, out, _ = go(
        capsys, "check", "--root", str(root), "--no-update", "--format", "json"
    )
    assert code == 1
    findings = json.loads(out)["findings"]
    assert any("both charters declare" in f["detail"] for f in findings)
    assert any(f["kind"] == "exception-expiry" for f in findings)

    (root / config_name).write_text(config, encoding="utf-8")
    code, out, _ = go(
        capsys, "check", "--root", str(root), "--no-update", "--format", "json"
    )
    assert code == 0, out
    assert load_baseline(root) == saved
    code, out, _ = go(
        capsys, "exceptions", "--root", str(root), "--propose", "--reason", REASON
    )
    assert code == 0
    assert identity not in out
    code, _, err = go(
        capsys, "accept", "edges", identity, "--root", str(root), "--reason", REASON
    )
    assert code == 2
    assert "not in the current measurement" in err
    code, _, _ = go(capsys, "update", "--root", str(root))
    assert code == 0
    assert load_baseline(root).sections == {
        "edges": {},
        "exceptions": {},
        "boundary-edges": {},
        "boundary-edges-full": {residual: Entry(1)},
    }


@pytest.mark.parametrize("legacy", [False, True])
def test_first_boundary_charter_seeds_then_ratchets(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    legacy: bool,
) -> None:
    """A charterless baseline takes the first charter's crossings, then ratchets."""
    modules = """[growth]
mode = "enforce"

[[module]]
name = "a"
paths = ["src/a/**"]
budget_lines = 100
reason = "r"
{charter}
[[module]]
name = "b"
paths = ["src/b/**"]
budget_lines = 100
reason = "r"

[[module]]
name = "c"
paths = ["src/c/**"]
budget_lines = 100
reason = "r"
"""
    name = "agent-practice-sprawl.toml"
    src, dst, other = "src/a/main.py", "src/b/impl.py", "src/c/impl.py"
    root = git_repo({name: modules.format(charter=""), src: "", dst: "", other: ""})
    sections: dict[str, dict[str, Entry]] = {"boundary-edges": {}} if legacy else {}
    save_baseline(root, Baseline(sections=sections, boundary_rule=0))
    edges = [FileEdge(src, dst)]
    monkeypatch.setattr(code_sources, "python_file_edges", lambda *_, **__: list(edges))
    selected = {"graph", "astgrep", "boundaries"}
    monkeypatch.setattr(
        measure_module, "REGISTRY", [s for s in REGISTRY if s.name in selected]
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", "true")
    check = ("check", "--root", str(root), "--no-update", "--format", "json")

    code, out, _ = go(capsys, "update", "--root", str(root))
    assert code == 0, out
    assert ("boundary-edges" in load_baseline(root).sections) is legacy

    (root / name).write_text(
        modules.format(charter='may_import = ["b"]\n'), encoding="utf-8"
    )
    if legacy:
        code, out, _ = go(capsys, *check)
        unsaved = [f for f in json.loads(out)["findings"] if f["kind"] == "baseline"]
        assert [(f["identity"], f["severity"]) for f in unsaved] == [
            ("boundary-edges", "fail")
        ], out
        assert "run update" in unsaved[0]["detail"]
    code, out, _ = go(capsys, "update", "--root", str(root))
    assert code == 0, out
    assert load_baseline(root).sections["boundary-edges"] == {"a->b": Entry(1)}
    code, out, _ = go(capsys, *check)
    assert code == 0, out
    assert not [f for f in json.loads(out)["findings"] if f["kind"] == "boundary-edges"]

    edges.append(FileEdge("src/a/other.py", dst))
    (root / "src/a/other.py").write_text("", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    code, out, _ = go(capsys, *check)
    grown = [f for f in json.loads(out)["findings"] if f["kind"] == "boundary-edges"]
    assert [(f["identity"], f["severity"]) for f in grown] == [("a->b", "warn")]

    edges.append(FileEdge(src, other))
    code, out, _ = go(capsys, *check)
    crossed = [f for f in json.loads(out)["findings"] if f["severity"] == "fail"]
    assert code != 0, out
    assert any("a" in f["identity"] and "c" in f["identity"] for f in crossed), out
