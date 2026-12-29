from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from agent_practice_sprawl.files import relative_posix, strip_extended
from agent_practice_sprawl.readers.duplication import (
    pair_id,
    parse_jscpd_report,
    run_jscpd,
)
from agent_practice_sprawl.readers.tool_result import ToolResult

if TYPE_CHECKING:
    import pytest

FIXTURES = Path(__file__).parent / "fixtures"
FAKE_TOOL = f"{sys.executable} {FIXTURES / 'fake_tool.py'}"
SAMPLE_ROOT = Path("/sample-root")


def fixture_text() -> str:
    return (FIXTURES / "jscpd-report.json").read_text(encoding="utf-8")


def clone(first: str, second: str, lines: int) -> dict[str, object]:
    return {
        "firstFile": {"name": first, "start": 1, "end": lines},
        "secondFile": {"name": second, "start": 10, "end": 9 + lines},
        "lines": lines,
    }


def report(*clones: dict[str, object]) -> str:
    return json.dumps({"duplicates": list(clones)})


def use_fake(monkeypatch: pytest.MonkeyPatch, output: Path, **env: str) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(output))
    for key, value in env.items():
        monkeypatch.setenv(key, value)


def test_parse_fixture_pair_and_lines() -> None:
    assert parse_jscpd_report(fixture_text(), SAMPLE_ROOT) == {
        "src/a.py <> src/b.py": 8
    }


def test_same_pair_summed() -> None:
    text = report(clone("a.py", "b.py", 6), clone("b.py", "a.py", 7))
    assert parse_jscpd_report(text, Path("/r")) == {"a.py <> b.py": 13}


def test_clone_inside_one_file_uses_same_path_twice() -> None:
    text = report(clone("/r/pkg/a.py", "/r/pkg/a.py", 5))
    assert parse_jscpd_report(text, Path("/r")) == {"pkg/a.py <> pkg/a.py": 5}


def test_lines_fall_back_to_range_when_field_missing() -> None:
    entry = clone("a.py", "b.py", 6)
    del entry["lines"]
    assert parse_jscpd_report(report(entry), Path("/r")) == {"a.py <> b.py": 6}


def test_pair_id_order_independent() -> None:
    assert pair_id("b.py", "a.py") == pair_id("a.py", "b.py") == "a.py <> b.py"


def test_jscpd_unavailable_returns_failed_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", str(tmp_path / "no-such-jscpd"))
    result = run_jscpd(tmp_path, ["a.py"], 5)
    assert isinstance(result, ToolResult)
    assert not result.ok
    assert "not found" in result.error


def test_run_jscpd_reads_report_from_output_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sample = tmp_path / "report.json"
    sample.write_text(
        fixture_text().replace("/sample-root", tmp_path.resolve().as_posix())
    )
    use_fake(monkeypatch, sample)
    assert run_jscpd(tmp_path, ["src/a.py", "src/b.py"], 5) == {
        "src/a.py <> src/b.py": 8
    }


def test_empty_paths_skip_the_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", str(tmp_path / "no-such-jscpd"))
    assert run_jscpd(tmp_path, [], 5) == {}


def test_tool_failure_passes_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = tmp_path / "empty.json"
    empty.write_text("{}")
    use_fake(monkeypatch, empty, FAKE_TOOL_EXIT="3", FAKE_TOOL_STDERR="boom")
    result = run_jscpd(tmp_path, ["a.py"], 5)
    assert isinstance(result, ToolResult)
    assert not result.ok
    assert "boom" in result.error


def test_garbage_report_is_unparseable_not_a_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad_inputs = [
        "not json {",
        "[]",
        '{"duplicates": "nope"}',
        '{"duplicates": [{"firstFile": {}}]}',
        '{"duplicates": [{"firstFile": {"name": 1}, "secondFile": {"name": 2}}]}',
        '{"duplicates": [null]}',
    ]
    for index, text in enumerate(bad_inputs):
        sample = tmp_path / f"bad{index}.json"
        sample.write_text(text)
        use_fake(monkeypatch, sample)
        result = run_jscpd(tmp_path, ["a.py"], 5)
        assert isinstance(result, ToolResult), text
        assert result.error == "jscpd: unparseable output", text


def test_missing_report_file_is_failed_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", f"{sys.executable} -c pass")
    result = run_jscpd(tmp_path, ["a.py"], 5)
    assert isinstance(result, ToolResult)
    assert result.error == "jscpd: no report written"


def test_run_jscpd_passes_min_tokens_and_min_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = tmp_path / "empty.json"
    empty.write_text('{"duplicates": []}')
    argv_file = tmp_path / "argv.json"
    use_fake(monkeypatch, empty, FAKE_TOOL_ARGV=str(argv_file))
    assert run_jscpd(tmp_path, ["a.py"], 8) == {}
    argv = json.loads(argv_file.read_text(encoding="utf-8"))
    assert argv[argv.index("--min-tokens") + 1] == "50"
    assert argv[argv.index("--min-lines") + 1] == "8"


def test_strip_extended_and_relative_posix_handle_windows_prefix() -> None:
    assert strip_extended(r"\\?\C:\repo\pkg\a.py") == r"C:\repo\pkg\a.py"
    assert strip_extended("//?/C:/repo/pkg/a.py") == "C:/repo/pkg/a.py"
    assert strip_extended(r"\\?\UNC\srv\share\a.py") == r"\\srv\share\a.py"
    assert relative_posix("//?//repo/pkg/a.py", Path("/repo")) == "pkg/a.py"
