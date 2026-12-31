from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline, Entry
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.checks.smell_sources import smells_python_source
from agent_practice_sprawl.checks.unparsed import (
    UNPARSED_NOTES,
    UNPARSED_PATHS,
    keep_unparsed_after_moves,
    restore_unparsed,
)
from agent_practice_sprawl.commands.report import info_notes, render_text
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.ratchet.update import improve
from agent_practice_sprawl.readers.functions import FunctionMetric
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.records import Measurement
from agent_practice_sprawl.smells import Tally
from agent_practice_sprawl.smells.catalogue import load_catalogue
from agent_practice_sprawl.smells.python import python_smells
from agent_practice_sprawl.smells.python_output import UnparsedFiles

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.smells.entries import Smell

PLUGIN = Path(__file__).resolve().parents[2]
CATALOGUE = PLUGIN / "rules" / "smells" / "catalogue.toml"
FIXTURES = Path(__file__).parents[1] / "fixtures"
SAMPLE = FIXTURES / "smells_python_sample"
FAKE = FIXTURES / "fake_smell_tool.py"
FILES = ["a.py", "b.py"]
FUNCS = [
    FunctionMetric("a.py", "swallow", 3, 5, 1, 5),
    FunctionMetric("a.py", "documented", 1, 6, 10, 16),
    FunctionMetric("a.py", "tangled", 9, 14, 19, 33),
    FunctionMetric("b.py", "two", 1, 3, 1, 4),
]


def catalogue(config: str = "[growth]\n") -> dict[str, Smell]:
    return load_catalogue(CATALOGUE, parse_config(config))


def command(stdout: Path | None, report: Path | None, code: int = 0) -> str:
    return f"{sys.executable} -S {FAKE} {stdout or '-'} {report or '-'} {code}"


def use_fakes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    cognitive: Sequence[int] = (0, 1, 39, 0),
    ruff_code: int = 1,
) -> None:
    for name in FILES:
        shutil.copyfile(SAMPLE / name, tmp_path / name)
    ruff = tmp_path / "ruff.json"
    ruff.write_text(
        (FIXTURES / "ruff-smells.json")
        .read_text(encoding="utf-8")
        .replace("/sample-root", tmp_path.resolve().as_posix()),
        encoding="utf-8",
    )
    rows: list[dict[str, object]] = json.loads(
        (FIXTURES / "complexipy-smells.json").read_text(encoding="utf-8")
    )
    for row, score in zip(rows, cognitive, strict=True):
        row["complexity"] = score
    report = tmp_path / "complexipy.json"
    report.write_text(json.dumps(rows), encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_RUFF", command(ruff, None, ruff_code))
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_PYDOCLINT",
        command(FIXTURES / "pydoclint-smells.txt", None, 1),
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_COMPLEXIPY", command(None, report))


def run(
    tmp_path: Path, cat: dict[str, Smell] | None = None, test_files: Sequence[str] = ()
) -> dict[str, dict[str, int]]:
    cat = cat or catalogue()
    result = python_smells(tmp_path, FILES, cat, Tally(FUNCS, test_files, cat))
    assert not isinstance(result, ToolResult), result.error
    return result


def test_bare_except_pass_is_swallowed_exception(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    assert run(tmp_path)["smell-swallowed-exception"] == {"a.py::swallow": 1}


def test_except_exception_pass_counts_once_though_two_rules_fire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    fired = {
        item["code"]
        for item in json.loads((FIXTURES / "ruff-smells.json").read_text("utf-8"))
        if item["location"]["row"] == 4
    }
    assert {"BLE001", "S110"} <= fired
    assert run(tmp_path)["smell-swallowed-exception"] == {"a.py::swallow": 1}


def test_commented_code_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use_fakes(monkeypatch, tmp_path)
    assert run(tmp_path)["smell-commented-out-code"] == {
        "a.py::<module>": 1,
        "b.py::two": 1,
    }


def test_todo_without_link(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use_fakes(monkeypatch, tmp_path)
    # TD002 (no author) and TD003 (no link) fire on each TODO, one place each.
    assert run(tmp_path)["smell-todo-without-owner"] == {
        "a.py::<module>": 1,
        "b.py::two": 1,
    }


def test_doc_param_mismatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use_fakes(monkeypatch, tmp_path)
    # DOC101 and DOC103 are mapped and share one place; DOC106 to DOC201 are not.
    assert run(tmp_path)["smell-doc-signature-mismatch"] == {"a.py::documented": 1}


def test_cognitive_over_15_fires_at_16_not_15(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path, cognitive=(0, 15, 16, 0))
    assert run(tmp_path)["smell-cognitive-complexity"] == {"a.py::tangled": 1}


def test_cognitive_threshold_comes_from_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path, cognitive=(0, 15, 16, 0))
    cat = catalogue("[smells.cognitive-complexity]\nthreshold = 14\n")
    assert run(tmp_path, cat)["smell-cognitive-complexity"] == {
        "a.py::swallow": 1,
        "a.py::tangled": 1,
    }


def test_enabled_smell_with_no_findings_has_empty_section(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path, cognitive=(0, 0, 0, 0))
    assert run(tmp_path)["smell-cognitive-complexity"] == {}


def test_off_smell_produces_no_section(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    cat = catalogue("[smells.commented-out-code]\nseverity = 'off'\n")
    result = run(tmp_path, cat)
    assert "smell-commented-out-code" not in result
    assert "smell-todo-without-owner" in result


def test_tool_with_all_smells_off_is_not_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_PYDOCLINT", str(tmp_path / "no-such-pydoclint")
    )
    cat = catalogue("[smells.doc-signature-mismatch]\nseverity = 'off'\n")
    assert "smell-doc-signature-mismatch" not in run(tmp_path, cat)


def test_comment_smells_drop_test_files_but_swallowed_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    result = run(tmp_path, test_files=["a.py"])
    assert result["smell-commented-out-code"] == {"b.py::two": 1}
    assert result["smell-todo-without-owner"] == {"b.py::two": 1}
    assert result["smell-swallowed-exception"] == {"a.py::swallow": 1}
    assert result["smell-doc-signature-mismatch"] == {"a.py::documented": 1}


def test_test_file_match_is_normalised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    result = run(tmp_path, test_files=["./a.py"])
    assert result["smell-commented-out-code"] == {"b.py::two": 1}


def test_ruff_is_isolated_ignores_noqa_and_selects_catalogue_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    argv = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_PYDOCLINT", str(tmp_path / "no-such-pydoclint")
    )
    ruff_only = catalogue(
        "[smells.doc-signature-mismatch]\nseverity = 'off'\n"
        "[smells.cognitive-complexity]\nseverity = 'off'\n"
    )
    run(tmp_path, ruff_only)
    args: list[str] = json.loads(argv.read_text(encoding="utf-8"))
    assert {"--isolated", "--ignore-noqa", "--no-cache"} <= set(args)
    assert args[args.index("--select") + 1] == (
        "ASYNC,BLE001,ERA001,FURB,PERF,S110,TD002,TD003"
    )
    assert args[-2:] == FILES


def test_ruff_unavailable_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_RUFF", str(tmp_path / "no-such-ruff"))
    result = python_smells(tmp_path, FILES, catalogue(), Tally(FUNCS, (), catalogue()))
    assert isinstance(result, ToolResult)
    assert not result.ok
    assert "not found" in result.error


def test_ruff_usage_error_exit_is_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path, ruff_code=2)
    result = python_smells(tmp_path, FILES, catalogue(), Tally(FUNCS, (), catalogue()))
    assert isinstance(result, ToolResult)
    assert "exit 2" in result.error


def test_garbage_output_is_unparseable_not_a_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    bad = tmp_path / "bad.json"
    for text in ("not json", "{}", "[1]", '[{"code": "S110", "filename": 3}]'):
        bad.write_text(text, encoding="utf-8")
        monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_RUFF", command(bad, None))
        result = python_smells(
            tmp_path, FILES, catalogue(), Tally(FUNCS, (), catalogue())
        )
        assert isinstance(result, ToolResult), text
        assert result.error == "ruff: unparseable output", text


def test_complexipy_without_report_is_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_COMPLEXIPY", command(None, None))
    result = python_smells(tmp_path, FILES, catalogue(), Tally(FUNCS, (), catalogue()))
    assert isinstance(result, ToolResult)
    assert result.error == "complexipy: no report written"


def test_complexipy_failed_file_is_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    rows = json.loads((tmp_path / "complexipy.json").read_text(encoding="utf-8"))
    for row in rows:
        if row["path"] == "b.py":
            row["complexity"] = 40
    report = tmp_path / "complexipy.json"
    report.write_text(json.dumps(rows), encoding="utf-8")
    stdout = tmp_path / "complexipy-out.txt"
    stdout.write_text(
        "Results saved at report.json\n"
        "error: Failed to process b.py - Please check file/folder exists"
        " or check syntax\n"
        "error: Failed to process not-in-batch.py - Please check file/folder"
        " exists or check syntax\n",
        encoding="utf-8",
    )
    argv = tmp_path / "complexipy-argv.json"
    recorder = tmp_path / "record_complexipy.py"
    recorder.write_text(
        "import json, os, shutil, sys\n"
        f"open({str(argv)!r}, 'w', encoding='utf-8').write(json.dumps(sys.argv[1:]))\n"
        f"sys.stdout.write(open({str(stdout)!r}, encoding='utf-8').read())\n"
        f"shutil.copyfile({str(report)!r}, sys.argv[sys.argv.index('--output') + 1])\n"
        "raise SystemExit(1)\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_COMPLEXIPY", f"{sys.executable} -S {recorder}"
    )
    noted = UnparsedFiles()
    result = python_smells(
        tmp_path, FILES, catalogue(), Tally(FUNCS, (), catalogue()), unparsed=noted
    )
    assert not isinstance(result, ToolResult)
    args: list[str] = json.loads(argv.read_text(encoding="utf-8"))
    assert args[args.index("--color") + 1] == "no"
    assert result["smell-cognitive-complexity"] == {"a.py::tangled": 1}
    assert result["smell-swallowed-exception"] == {"a.py::swallow": 1}
    assert noted.note_lines() == ["complexipy left out b.py: cannot parse it"]
    restore_unparsed(
        result,
        noted,
        Baseline(sections={"smell-cognitive-complexity": {"b.py::two": Entry(3)}}),
        catalogue(),
    )
    assert result["smell-cognitive-complexity"]["b.py::two"] == 3


def test_complexipy_failure_without_a_named_file_still_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    stdout = tmp_path / "complexipy-out.txt"
    stdout.write_text("error: exploded\n", encoding="utf-8")
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_COMPLEXIPY",
        command(stdout, tmp_path / "complexipy.json", 1),
    )
    result = python_smells(tmp_path, FILES, catalogue(), Tally(FUNCS, (), catalogue()))
    assert isinstance(result, ToolResult)
    assert "exit 1" in result.error
    assert "exploded" in result.error


def test_pydoclint_crash_is_not_a_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    crash = tmp_path / "crash.txt"
    crash.write_text("Traceback (most recent call last):\nValueError: boom\n")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_PYDOCLINT", command(crash, None, 1))
    result = python_smells(tmp_path, FILES, catalogue(), Tally(FUNCS, (), catalogue()))
    assert isinstance(result, ToolResult)
    assert result.error.startswith("pydoclint: no report")
    assert "ValueError: boom" in result.error


def _with_ruff_syntax_error(tmp_path: Path) -> None:
    """Real a.py findings, plus one invalid-syntax finding for b.py."""
    findings: list[dict[str, object]] = json.loads(
        (FIXTURES / "ruff-smells.json")
        .read_text(encoding="utf-8")
        .replace("/sample-root", tmp_path.resolve().as_posix())
    )
    findings.append(
        {
            "code": "invalid-syntax",
            "filename": str(tmp_path / "b.py"),
            "location": {"row": 1, "column": 7},
        }
    )
    broken = tmp_path / "syntax.json"
    broken.write_text(json.dumps(findings), encoding="utf-8")


def test_ruff_invalid_syntax_leaves_that_file_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    _with_ruff_syntax_error(tmp_path)
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_RUFF", command(tmp_path / "syntax.json", None, 1)
    )
    noted = UnparsedFiles()
    result = python_smells(
        tmp_path, FILES, catalogue(), Tally(FUNCS, (), catalogue()), unparsed=noted
    )
    assert not isinstance(result, ToolResult)
    assert result["smell-swallowed-exception"] == {"a.py::swallow": 1}
    assert "b.py::two" not in result["smell-commented-out-code"]
    assert result["smell-commented-out-code"]["a.py::<module>"] == 1
    assert noted.note_lines() == ["ruff left out b.py: cannot parse it"]


def test_pydoclint_doc002_leaves_that_file_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    broken = tmp_path / "doc002.txt"
    broken.write_text(
        (FIXTURES / "pydoclint-smells.txt").read_text(encoding="utf-8")
        + "b.py:0: DOC002: Syntax errors; cannot parse this Python file.\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_PYDOCLINT", command(broken, None, 1))
    noted = UnparsedFiles()
    result = python_smells(
        tmp_path, FILES, catalogue(), Tally(FUNCS, (), catalogue()), unparsed=noted
    )
    assert not isinstance(result, ToolResult)
    assert result["smell-doc-signature-mismatch"] == {"a.py::documented": 1}
    assert noted.note_lines() == ["pydoclint left out b.py: cannot parse it"]


def test_skipped_file_keeps_baseline_when_every_feeding_tool_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    _with_ruff_syntax_error(tmp_path)
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_RUFF", command(tmp_path / "syntax.json", None, 1)
    )
    doc = tmp_path / "doc002.txt"
    doc.write_text(
        (FIXTURES / "pydoclint-smells.txt").read_text(encoding="utf-8")
        + "b.py:0: DOC002: Syntax errors; cannot parse this Python file.\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_PYDOCLINT", command(doc, None, 1))
    cat = catalogue()
    baseline = Baseline(
        sections={
            "smell-commented-out-code": {
                "a.py::<module>": Entry(1),
                "b.py::two": Entry(2),
            },
            "smell-doc-signature-mismatch": {"b.py::documented": Entry(4)},
            "smell-cognitive-complexity": {"b.py::two": Entry(3)},
        }
    )
    shared = SharedInputs(
        files=FILES,
        test_files=[],
        functions=list(FUNCS),
        baseline=baseline,
        catalogue=cat,
    )
    result = smells_python_source(tmp_path, parse_config("[growth]\n"), shared)
    assert not isinstance(result, ToolResult)
    comments = shared.smells["smells-python"]["smell-commented-out-code"]
    assert comments["a.py::<module>"] == 1
    assert comments["b.py::two"] == 2
    assert shared.smells["smells-python"]["smell-doc-signature-mismatch"] == {
        "a.py::documented": 1,
        "b.py::documented": 4,
    }
    assert (
        "b.py::two" not in shared.smells["smells-python"]["smell-cognitive-complexity"]
    )
    notes = result.extra[UNPARSED_NOTES]
    assert notes == [
        "pydoclint left out b.py: cannot parse it",
        "ruff left out b.py: cannot parse it",
    ]
    assert result.extra[UNPARSED_PATHS] == {"pydoclint": ["b.py"], "ruff": ["b.py"]}
    shown = render_text([], "observe", info_notes(_notes_measurement(notes)))
    assert "INFO ruff left out b.py: cannot parse it" in shown
    assert "INFO pydoclint left out b.py: cannot parse it" in shown


def test_one_tool_still_measuring_a_file_does_not_restore_it() -> None:
    counts: dict[str, dict[str, int]] = {
        "smell-commented-out-code": {},
        "smell-doc-signature-mismatch": {"b.py::documented": 1},
    }
    skipped = UnparsedFiles()
    skipped.add("ruff", {"b.py"})
    baseline = Baseline(
        sections={
            "smell-commented-out-code": {"b.py::two": Entry(2)},
            "smell-doc-signature-mismatch": {"b.py::documented": Entry(9)},
        }
    )
    restore_unparsed(counts, skipped, baseline, catalogue())
    assert counts["smell-commented-out-code"] == {"b.py::two": 2}
    assert counts["smell-doc-signature-mismatch"] == {"b.py::documented": 1}


def test_renamed_skipped_file_is_restored_on_the_new_path() -> None:
    counts: dict[str, dict[str, int]] = {
        "smell-commented-out-code": {"a.py::<module>": 1}
    }
    cfg = parse_config("[growth]\n")
    moved = Baseline(sections={"smell-commented-out-code": {"b.py::two": Entry(2)}})
    measurement = Measurement(
        module_lines={},
        counts=counts,
        extra={UNPARSED_PATHS: {"ruff": ["b.py"]}},
        large_files={},
        unavailable={},
        sections_by_source={"smells": ["smell-commented-out-code"]},
    )
    dropped = improve(moved, measurement)
    assert "b.py::two" not in dropped.sections["smell-commented-out-code"]
    keep_unparsed_after_moves(measurement, moved, cfg)
    assert counts["smell-commented-out-code"]["b.py::two"] == 2
    kept = improve(moved, measurement)
    assert kept.sections["smell-commented-out-code"]["b.py::two"].value == 2


def _notes_measurement(notes: object) -> Measurement:
    return Measurement(
        module_lines={},
        counts={},
        extra={UNPARSED_NOTES: notes},
        large_files={},
        unavailable={},
        sections_by_source={},
    )


def test_listed_file_that_does_not_exist_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    (tmp_path / "b.py").unlink()
    result = python_smells(tmp_path, FILES, catalogue(), Tally(FUNCS, (), catalogue()))
    assert isinstance(result, ToolResult)
    assert "not found: b.py" in result.error


def test_no_python_files_runs_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_RUFF", str(tmp_path / "no-such-ruff"))
    result = python_smells(
        tmp_path, ["notes.md"], catalogue(), Tally([], (), catalogue())
    )
    assert result
    assert isinstance(result, dict)
    assert all(not section for section in result.values())


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("uvx") is None, reason="uvx is not on PATH")
def test_real_tools_on_sample(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("RUFF", "PYDOCLINT", "COMPLEXIPY"):
        monkeypatch.delenv(f"AGENT_PRACTICE_SPRAWL_{name}", raising=False)
    shutil.copytree(SAMPLE, tmp_path / "repo")
    root = tmp_path / "repo"
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    result = python_smells(root, FILES, catalogue(), Tally(FUNCS, (), catalogue()))
    assert not isinstance(result, ToolResult), result.error
    assert result["smell-swallowed-exception"] == {"a.py::swallow": 1}
    assert result["smell-doc-signature-mismatch"] == {"a.py::documented": 1}
    assert result["smell-cognitive-complexity"] == {"a.py::tangled": 1}
    assert result["smell-commented-out-code"] == {"a.py::<module>": 1, "b.py::two": 1}
    print("slow real-tool test ran")
    assert sorted(path.name for path in root.iterdir() if path.is_file()) == FILES


def fake_uvx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put a ``uvx`` on PATH that records its arguments and prints nothing."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    record = tmp_path / "uvx-argv.json"
    script = bin_dir / "uvx"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"open({str(record)!r}, 'w').write(json.dumps(sys.argv[1:]))\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_PYDOCLINT", raising=False)
    return record


def pydoclint_only() -> dict[str, Smell]:
    return {
        smell_id: (
            smell
            if smell_id == "doc-signature-mismatch"
            else replace(smell, severity="off")
        )
        for smell_id, smell in catalogue().items()
    }


@pytest.mark.parametrize(
    ("pyproject", "expected"),
    [
        ('[project]\nrequires-python = ">=3.14"\n', ["--python", "3.14"]),
        ('[project]\nrequires-python = "<4, ~=3.12"\n', ["--python", "3.12"]),
        ('[project]\nname = "x"\n', []),
        ('[project]\nrequires-python = ">3.10"\n', []),
        ("not toml [", []),
        (None, []),
    ],
)
def test_pydoclint_runs_under_the_repos_minimum_python(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    pyproject: str | None,
    expected: list[str],
) -> None:
    use_fakes(monkeypatch, tmp_path)
    record = fake_uvx(tmp_path, monkeypatch)
    if pyproject is not None:
        (tmp_path / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    cat = pydoclint_only()
    python_smells(tmp_path, FILES, cat, Tally(FUNCS, (), cat))
    args: list[str] = json.loads(record.read_text(encoding="utf-8"))
    assert args[: len(expected) + 1] == [*expected, "pydoclint==0.12.0"]


def test_pydoclint_override_is_used_as_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fakes(monkeypatch, tmp_path)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nrequires-python = ">=3.14"\n', encoding="utf-8"
    )
    argv = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    cat = pydoclint_only()
    python_smells(tmp_path, FILES, cat, Tally(FUNCS, (), cat))
    args: list[str] = json.loads(argv.read_text(encoding="utf-8"))
    assert "--python" not in args
    assert args[0] == "--config"


def test_ruff_gets_no_target_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An explicit older target makes ruff call newer syntax invalid-syntax,
    which fails the source; without one it parses every version (Ruling 1b-Y)."""
    use_fakes(monkeypatch, tmp_path)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nrequires-python = ">=3.10"\n', encoding="utf-8"
    )
    argv = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_PYDOCLINT", str(tmp_path / "no-such-pydoclint")
    )
    ruff_only = catalogue(
        "[smells.doc-signature-mismatch]\nseverity = 'off'\n"
        "[smells.cognitive-complexity]\nseverity = 'off'\n"
    )
    run(tmp_path, ruff_only)
    args: list[str] = json.loads(argv.read_text(encoding="utf-8"))
    assert "check" in args
    assert not any(arg.startswith("--target-version") for arg in args)


NEW_SYNTAX = '''\
def handle(value):
    """Handle it.

    Args:
        value: the value.
    """
    try:
        return int(value)
    except ValueError, TypeError:
        return 0
'''


def _uv_has_python_314() -> bool:
    if shutil.which("uv") is None:
        return False
    found = subprocess.run(
        ["uv", "python", "find", "3.14"], capture_output=True, check=False
    )
    return found.returncode == 0


@pytest.mark.slow
@pytest.mark.skipif(not _uv_has_python_314(), reason="uv cannot provide Python 3.14")
def test_real_tools_parse_python_314_syntax(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("RUFF", "PYDOCLINT", "COMPLEXIPY"):
        monkeypatch.delenv(f"AGENT_PRACTICE_SPRAWL_{name}", raising=False)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\nrequires-python = ">=3.14"\n', encoding="utf-8"
    )
    (tmp_path / "new.py").write_text(NEW_SYNTAX, encoding="utf-8")
    funcs = [FunctionMetric("new.py", "handle", 3, 8, 1, 10)]
    result = python_smells(
        tmp_path, ["new.py"], catalogue(), Tally(funcs, (), catalogue())
    )
    assert not isinstance(result, ToolResult), result.error
    print("slow python 3.14 syntax test ran")
