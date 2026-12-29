from __future__ import annotations

import datetime
import json
import os
import stat
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline, Entry, load_baseline, save_baseline
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.perf import measurement as perf_measure
from agent_practice_sprawl.perf.budgets import judge_perf, orphan_findings, ratchet_perf
from agent_practice_sprawl.perf.measurement import run_budget
from agent_practice_sprawl.ratchet.update import (
    Acceptance,
    AcceptError,
    accept,
)
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.records import Measurement
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from agent_practice_sprawl.config.perf import PerfBudget

REASON = "the owner agreed this stays for now"
WALL = '[[perf]]\nname = "w"\nkind = "wall"\ncommand = ["prog"]\nreason = "r"\n'


def budget(
    kind: str,
    *,
    name: str = "b",
    command: tuple[str, ...] = (),
    paths: tuple[str, ...] = (),
    tolerance: int = 0,
) -> PerfBudget:
    what = (
        f"paths = {json.dumps(list(paths))}\n"
        if kind == "bytes"
        else f"command = {json.dumps(list(command or ('x',)))}\n"
    )
    config = parse_config(
        f'[[perf]]\nname = "{name}"\nkind = "{kind}"\n{what}'
        f'tolerance_pct = {tolerance}\nreason = "r"\n'
    )
    return config.perf[0]


def script(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def fake_valgrind(bin_dir: Path, ir: int) -> None:
    script(
        bin_dir / "valgrind",
        "import sys\n"
        "out = next(a for a in sys.argv if a.startswith('--callgrind-out-file='))\n"
        f"open(out.split('=', 1)[1], 'w').write('events: Ir\\nsummary: {ir}\\n')\n",
    )


def only_path(monkeypatch: pytest.MonkeyPatch, bin_dir: Path) -> None:
    bin_dir.mkdir(exist_ok=True)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{Path(sys.executable).parent}")


def fake_count(path: Path, last_line: str, noise: str = "") -> tuple[str, ...]:
    script(path, f"print({noise!r})\nprint({last_line!r})\n")
    return (str(path),)


def test_count_rise_fails_drop_improves() -> None:
    b = budget("count", name="preview", command=("x",))
    base = {"preview.hashes": Entry(3), "preview.reads": Entry(4)}
    findings = judge_perf({"hashes": 5, "reads": 2}, base, b)
    assert [(f.kind, f.identity, f.severity) for f in findings] == [
        ("perf", "preview.hashes", "fail")
    ]
    saved = ratchet_perf(
        Baseline(sections={"perf": base}), {"preview.hashes": 5, "preview.reads": 2}
    )
    assert {k: e.value for k, e in saved.sections["perf"].items()} == {
        "preview.hashes": 3,
        "preview.reads": 2,
    }


def test_instructions_within_2pct_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = tmp_path / "bin"
    fake_valgrind(bin_dir, 101_900)
    only_path(monkeypatch, bin_dir)
    b = budget("instructions", name="hot", command=("prog",), tolerance=2)
    now = run_budget(tmp_path, b)
    assert now == {"hot": 101_900}
    assert isinstance(now, dict)
    assert judge_perf(now, {"hot": Entry(100_000)}, b) == []
    over = judge_perf({"hot": 102_001}, {"hot": Entry(100_000)}, b)
    assert [f.severity for f in over] == ["fail"]


def test_valgrind_missing_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    only_path(monkeypatch, tmp_path / "empty-bin")
    b = budget("instructions", command=("prog",))
    result = run_budget(tmp_path, b)
    assert isinstance(result, ToolResult)
    assert not result.ok
    assert "valgrind" in result.error


def test_bytes_counts_hardlink_once_skips_symlinks(tmp_path: Path) -> None:
    folder = tmp_path / "titles"
    (folder / "sub").mkdir(parents=True)
    (folder / "a.txt").write_bytes(b"a" * 10)
    os.link(folder / "a.txt", folder / "sub" / "a-link.txt")
    (folder / "sub" / "b.txt").write_bytes(b"b" * 5)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "big.bin").write_bytes(b"z" * 1000)
    (folder / "file-link").symlink_to(outside / "big.bin")
    (folder / "dir-link").symlink_to(outside, target_is_directory=True)
    b = budget("bytes", name="titles", paths=("titles/**",))
    assert run_budget(tmp_path, b) == {"titles": 15}
    absolute = budget("bytes", name="titles", paths=(f"{folder}/**",))
    assert run_budget(tmp_path / "elsewhere", absolute) == {"titles": 15}


@pytest.mark.parametrize(
    ("counts", "args", "stop"),
    [
        ("", ["--warmup", "1"], 1800),
        ("runs = 5\nwarmup = 0\n", ["--warmup", "0", "--runs", "5"], 1800),
        ("runs = 23\nwarmup = 10\n", ["--warmup", "10", "--runs", "23"], 5400),
    ],
)
def test_wall_run_counts_reach_hyperfine_and_scale_its_time_limit(
    monkeypatch: pytest.MonkeyPatch, counts: str, args: list[str], stop: int
) -> None:
    calls: list[tuple[list[str], float]] = []

    def record(_env: str, _tool: object, args: list[str], _cwd: Path, limit: float):
        calls.append((args[2:-1], limit))
        return failed("not run")

    monkeypatch.setattr(perf_measure, "run_tool", record)
    b = parse_config(WALL + counts).perf[0]
    assert run_budget(Path(), b) == failed("not run")
    assert calls == [(args, stop)]


@pytest.mark.parametrize(
    "bad", ["runs = 1", "runs = 101", "warmup = -1", "warmup = 11"]
)
def test_config_bounds_wall_run_counts(bad: str) -> None:
    with pytest.raises(ConfigError, match="must be from"):
        parse_config(WALL + bad)
    with pytest.raises(ConfigError, match="only a wall budget"):
        parse_config(WALL.replace("wall", "count") + bad)


def test_noisy_prefix_lines_last_line_json(tmp_path: Path) -> None:
    command = fake_count(tmp_path / "ok.py", '{"a": 3, "b": 0}', noise="warming up")
    assert run_budget(tmp_path, budget("count", command=command)) == {"a": 3, "b": 0}
    bad = fake_count(tmp_path / "bad.py", "not json at all", noise='{"a": 1}')
    result = run_budget(tmp_path, budget("count", command=bad))
    assert isinstance(result, ToolResult)
    assert "not json at all" in result.error


def test_nonzero_exit_is_unavailable_with_stderr(tmp_path: Path) -> None:
    path = script(
        tmp_path / "boom.py",
        "import sys\nprint('first', file=sys.stderr)\nprint('last words', file=sys.stderr)\nsys.exit(3)\n",
    )
    result = run_budget(tmp_path, budget("count", command=(str(path),)))
    assert isinstance(result, ToolResult)
    assert "last words" in result.error


def test_accept_raises_perf_baseline() -> None:
    m = Measurement({}, {"perf": {"p.a": 7}}, {}, {}, {}, {})
    base = Baseline(sections={"perf": {"p.a": Entry(5)}})
    new = accept(
        base, m, "perf", "p.a", Acceptance(REASON, datetime.date(2026, 11, 23))
    )
    assert new.sections["perf"]["p.a"].value == 7
    with pytest.raises(AcceptError):
        accept(
            base, m, "perf", "p.zzz", Acceptance(REASON, datetime.date(2026, 11, 23))
        )


def repo(tmp_path: Path, toml: str) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "agent-practice-sprawl.toml").write_text(toml, encoding="utf-8")
    return root


def perf_repo(tmp_path: Path, command: tuple[str, ...]) -> Path:
    body = f'kind = "count"\ncommand = {json.dumps(list(command))}\nreason = "r"\n'
    budgets = [f'[[perf]]\nname = "{name}"\n{body}' for name in ("p", "q")]
    return repo(tmp_path, '[growth]\nmode = "enforce"\n' + "".join(budgets))


def test_cli_perf_name_seeds_judges_and_improves(tmp_path: Path) -> None:
    root = perf_repo(tmp_path, fake_count(tmp_path / "c.py", '{"a": 5}'))
    assert main(["perf", "--root", str(root), "--name", "p"]) == 0
    loaded = load_baseline(root)
    assert set(loaded.sections["perf"]) == {"p.a"}
    save_baseline(root, Baseline(sections={"perf": {"p.a": Entry(9), "q.a": Entry(1)}}))
    assert main(["perf", "--root", str(root), "--name", "p"]) == 0
    assert load_baseline(root).sections["perf"] == {"p.a": Entry(5), "q.a": Entry(1)}
    save_baseline(root, Baseline(sections={"perf": {"p.a": Entry(2)}}))
    assert main(["perf", "--root", str(root), "--name", "p", "--no-update"]) == 1
    assert load_baseline(root).sections["perf"]["p.a"].value == 2
    assert main(["accept", "perf", "p.a", "--reason", REASON, "--root", str(root)]) == 0
    assert load_baseline(root).sections["perf"]["p.a"].value == 5


def test_cli_perf_unavailable_exits_nonzero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = perf_repo(tmp_path, (str(tmp_path / "missing-tool"),))
    assert main(["perf", "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert "perf p: tool unavailable" in out
    assert "missing-tool" in out


def test_cli_accept_perf_measures_each_selected_budget_once(tmp_path: Path) -> None:
    calls = tmp_path / "calls"
    command = script(
        tmp_path / "count.py",
        f"with open({str(calls)!r}, 'a') as log:\n    log.write('run\\n')\n"
        """print('{"a": 5, "b": 6}')\n""",
    )
    root = perf_repo(tmp_path, (str(command),))
    assert (
        main(["accept", "perf", "p.a", "p.b", "--reason", REASON, "--root", str(root)])
        == 0
    )
    assert calls.read_text(encoding="utf-8") == "run\n"
    entries = load_baseline(root).sections["perf"]
    assert {ident: entry.value for ident, entry in entries.items()} == {
        "p.a": 5,
        "p.b": 6,
    }


def bytes_repo(tmp_path: Path, paths: str) -> Path:
    toml = f'[[perf]]\nname = "t"\nkind = "bytes"\npaths = [{json.dumps(paths)}]\nreason = "r"\n'
    root = repo(tmp_path, toml)
    save_baseline(root, Baseline(sections={"perf": {"t": Entry(100)}}))
    return root


def test_bytes_missing_path_unavailable_baseline_unchanged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = bytes_repo(tmp_path, str(tmp_path / "unmounted" / "**"))
    assert main(["perf", "--root", str(root)]) == 1
    assert "tool unavailable" in capsys.readouterr().out
    assert load_baseline(root).sections["perf"]["t"].value == 100
    empty = budget("bytes", paths=("nothing/*.txt",))
    (tmp_path / "nothing").mkdir()
    result = run_budget(tmp_path, empty)
    assert isinstance(result, ToolResult)
    assert "matches no files" in result.error


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="needs a non-root POSIX user; chmod 0 does not hide a directory otherwise",
)
def test_bytes_unreadable_folder_unavailable(tmp_path: Path) -> None:
    folder = tmp_path / "data"
    (folder / "locked").mkdir(parents=True)
    (folder / "a.txt").write_bytes(b"a")
    (folder / "locked" / "b.txt").write_bytes(b"b")
    (folder / "locked").chmod(0)
    try:
        result = run_budget(tmp_path, budget("bytes", paths=("data/**",)))
    finally:
        (folder / "locked").chmod(0o755)
    assert isinstance(result, ToolResult)
    assert "cannot read" in result.error


def test_config_rejects_paths_on_command_kind_and_command_on_bytes() -> None:
    head = '[[perf]]\nname = "x"\nreason = "r"\n'
    with pytest.raises(ConfigError, match="no paths"):
        parse_config(head + 'kind = "count"\ncommand = ["a"]\npaths = ["p"]\n')
    with pytest.raises(ConfigError, match="no command"):
        parse_config(head + 'kind = "bytes"\ncommand = ["a"]\npaths = ["p"]\n')


def test_missing_count_key_fails_and_new_key_warns() -> None:
    b = budget("count", name="p")
    base = {"p.a": Entry(3), "p.gone": Entry(4)}
    findings = judge_perf({"a": 3, "fresh": 9}, base, b)
    assert [(f.identity, f.severity, f.detail) for f in findings] == [
        ("p.gone", "fail", "missing from this run (baseline 4)"),
        ("p.fresh", "warn", "new key, seeded at 9"),
    ]


def test_first_run_of_a_budget_has_no_coverage_findings() -> None:
    assert judge_perf({"a": 3}, {"q.a": Entry(1)}, budget("count", name="p")) == []


def test_missing_instructions_fails_and_missing_wall_warns() -> None:
    ins = judge_perf({}, {"hot": Entry(7)}, budget("instructions", name="hot"))
    assert [(f.identity, f.severity) for f in ins] == [("hot", "fail")]
    byt = judge_perf({}, {"t": Entry(7)}, budget("bytes", name="t", paths=("a",)))
    assert [f.severity for f in byt] == ["fail"]
    wall = judge_perf({}, {"w": Entry(7)}, budget("wall", name="w"))
    assert [(f.severity, f.detail) for f in wall] == [
        ("warn", "missing from this run (baseline 7 us)")
    ]


def test_removed_budget_entries_warn_and_are_kept() -> None:
    kept = budget("count", name="p")
    base = {"p.a": Entry(1), "old.a": Entry(2), "oldbytes": Entry(3)}
    findings = orphan_findings([kept], base)
    assert [(f.identity, f.severity, f.detail) for f in findings] == [
        ("old.a", "warn", "budget no longer in agent-practice-sprawl.toml"),
        ("oldbytes", "warn", "budget no longer in agent-practice-sprawl.toml"),
    ]


def test_cli_perf_output_seeded_prefix_unit_and_orphans(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = perf_repo(tmp_path, fake_count(tmp_path / "c.py", '{"a": 5}'))
    assert main(["perf", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "seeded p.a at 5\n" in out
    assert "seeded q.a at 5\n" in out
    save_baseline(
        root,
        Baseline(
            sections={"perf": {"p.a": Entry(2), "q.a": Entry(5), "dead": Entry(1)}}
        ),
    )
    assert main(["perf", "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert "FAIL perf p.a: 5 (baseline 2, tolerance 0%)" in out
    assert "WARN perf dead: budget no longer in agent-practice-sprawl.toml" in out
    assert "seeded" not in out
    assert load_baseline(root).sections["perf"]["dead"].value == 1


def test_cli_perf_wall_shows_microseconds_and_only_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bin_dir = tmp_path / "bin"
    script(
        bin_dir / "hyperfine",
        "import json, sys\n"
        "out = sys.argv[sys.argv.index('--export-json') + 1]\n"
        "json.dump({'results': [{'mean': 0.25}]}, open(out, 'w'))\n",
    )
    only_path(monkeypatch, bin_dir)
    root = repo(tmp_path, f'[growth]\nmode = "enforce"\n{WALL}runs = 5\n')
    assert main(["perf", "--root", str(root)]) == 0
    assert "seeded w at 250000 us, 5 runs after 1 warmup\n" in capsys.readouterr().out
    save_baseline(root, Baseline(sections={"perf": {"w": Entry(100_000)}}))
    assert main(["perf", "--root", str(root)]) == 0
    assert (
        "WARN perf w: 250000 us (baseline 100000 us, tolerance 0%, 5 runs after 1 warmup)"
        in capsys.readouterr().out
    )


@pytest.mark.parametrize(
    ("unit", "exit_code"),
    [("second", 0), ("byte", 0), ("second", 1), ("second", False)],
)
def test_hyperfine_v2_wall_samples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unit: str, exit_code: int
) -> None:
    from agent_practice_sprawl.score_evidence import weekly

    summary = {"time_wall_clock": {"mean": 0.25, "unit": unit}}
    samples = [
        {"time_wall_clock": {"value": v, "unit": "second"}, "exit_code": exit_code}
        for v in (0.2, 0.3)
    ]
    payload = {
        "schema_version": 2,
        "results": [{"summary": summary, "measurements": samples}],
    }
    script(
        tmp_path / "hyperfine",
        "import sys\n" + f"open(sys.argv[2], 'w').write({json.dumps(payload)!r})\n",
    )
    only_path(monkeypatch, tmp_path)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    result = run_budget(tmp_path, budget("wall", name="ci", command=("just", "ci")))
    if unit != "second" or exit_code or isinstance(exit_code, bool):
        assert isinstance(result, ToolResult)
        assert not result.ok
        assert weekly(tmp_path) == {}
    else:
        assert result == {"ci": 250_000}
        assert weekly(tmp_path)["gate_samples"] == 2
        assert weekly(tmp_path)["gate_mean_ms"] == 250
