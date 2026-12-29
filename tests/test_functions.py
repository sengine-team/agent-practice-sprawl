from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from agent_practice_sprawl.readers.functions import (
    FunctionMetric,
    enclosing,
    function_id,
    function_ids,
    parse_lizard_csv,
    run_lizard,
)
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.readers.tools import run_tool

if TYPE_CHECKING:
    import pytest

FIXTURES = Path(__file__).parent / "fixtures"
FAKE_TOOL = f"{sys.executable} {FIXTURES / 'fake_tool.py'}"


def metric(path: str, name: str, line: int, end: int, ccn: int = 1) -> FunctionMetric:
    return FunctionMetric(
        path=path, name=name, ccn=ccn, nloc=end - line + 1, line=line, end_line=end
    )


def fixture_text() -> str:
    return (FIXTURES / "lizard.csv").read_text(encoding="utf-8")


def test_parse_fixture() -> None:
    funcs = parse_lizard_csv(fixture_text())
    by_id = {function_id(m): m for m in funcs}
    py = by_id["src/sample.py::tangled"]
    assert py.ccn == 18
    assert (py.line, py.end_line) == (1, 37)
    assert by_id["src/sample.ts::tangled"].ccn == 18
    assert by_id["src/sample.py::simple"].ccn == 1


def test_cpp_keywords_dropped() -> None:
    raw = fixture_text()
    assert '"requires"' in raw
    names = {m.name for m in parse_lizard_csv(raw)}
    assert "requires" not in names
    assert "twice" in names
    extra = (
        '1,1,1,0,1,"decltype@1-1@a.cpp","a.cpp","decltype","decltype(x)",1,1\n'
        '1,1,1,0,1,"noexcept@2-2@a.cpp","a.cpp","noexcept","noexcept(x)",2,2\n'
        '1,1,1,0,1,"static_assert@3-3@a.cpp","a.cpp","static_assert","s",3,3\n'
    )
    assert parse_lizard_csv(extra) == []


def test_header_row_maps_columns_by_name() -> None:
    text = "end,start,name,file,ccn,nloc\n9,3,f,a.py,4,7\n"
    assert parse_lizard_csv(text) == [metric("a.py", "f", 3, 9, ccn=4)]


def test_overloads_get_suffix() -> None:
    funcs = parse_lizard_csv(fixture_text())
    pairs = function_ids(funcs)
    ids = [fid for fid, m in pairs if m.name == "pick"]
    assert ids == ["src/sample.cpp::pick", "src/sample.cpp::pick#2"]
    assert len({fid for fid, _ in pairs}) == len(pairs)


def test_suffix_follows_line_order_not_input_order() -> None:
    later = metric("a.cpp", "f", 20, 25)
    earlier = metric("a.cpp", "f", 5, 9)
    third = metric("a.cpp", "f", 30, 31)
    other_file = metric("b.cpp", "f", 1, 2)
    pairs = function_ids([later, third, earlier, other_file])
    assert pairs == [
        ("a.cpp::f#2", later),
        ("a.cpp::f#3", third),
        ("a.cpp::f", earlier),
        ("b.cpp::f", other_file),
    ]


def test_enclosing_returns_innermost_or_module() -> None:
    outer = metric("a.py", "outer", 1, 20)
    inner = metric("a.py", "inner", 5, 8)
    elsewhere = metric("b.py", "other", 1, 50)
    funcs = [outer, inner, elsewhere]
    assert enclosing(funcs, "a.py", 6) == "inner"
    assert enclosing(funcs, "a.py", 10) == "outer"
    assert enclosing(funcs, "a.py", 30) == "<module>"
    assert enclosing(funcs, "c.py", 1) == "<module>"


def test_tool_missing_returns_failed_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", "/nonexistent")
    result = run_tool("AGENT_PRACTICE_SPRAWL_LIZARD", ("lizard",), [], tmp_path, 5)
    assert result.ok is False
    assert "not found" in result.error
    assert "\n" not in result.error


def test_tool_nonzero_exit_is_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_EXIT", "3")
    monkeypatch.setenv("FAKE_TOOL_STDERR", "boom\nsecond line")
    result = run_tool("AGENT_PRACTICE_SPRAWL_LIZARD", ("lizard",), [], tmp_path, 30)
    assert result.ok is False
    assert "3" in result.error
    assert "second line" in result.error
    assert "\n" not in result.error


def test_tool_error_skips_npm_notice_and_warn_lines(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_EXIT", "1")
    monkeypatch.setenv(
        "FAKE_TOOL_STDERR",
        "npm notice New version\nnpm warn deprecated x\nreal error here\nnpm notice tail",
    )
    result = run_tool("AGENT_PRACTICE_SPRAWL_LIZARD", ("npx",), [], tmp_path, 30)
    assert result.error.endswith("exit 1: real error here")


def test_tool_error_falls_back_to_exit_when_only_npm_lines(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_EXIT", "1")
    monkeypatch.setenv("FAKE_TOOL_STDERR", "npm notice only")
    result = run_tool("AGENT_PRACTICE_SPRAWL_LIZARD", ("npx",), [], tmp_path, 30)
    assert result.error.endswith("exit 1")


def test_tool_timeout_is_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_SLEEP", "5")
    result = run_tool("AGENT_PRACTICE_SPRAWL_LIZARD", ("lizard",), [], tmp_path, 0.2)
    assert result.ok is False
    assert "timeout" in result.error


def test_tool_uses_default_when_env_unset(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_LIZARD", raising=False)
    result = run_tool(
        "AGENT_PRACTICE_SPRAWL_LIZARD",
        (sys.executable, "-c", "print('hi')"),
        [],
        tmp_path,
        30,
    )
    assert result == ToolResult(ok=True, stdout="hi\n", error="")


def test_run_lizard_passes_paths_by_list_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(FIXTURES / "lizard.csv"))
    captured = tmp_path / "captured.txt"
    monkeypatch.setenv("FAKE_TOOL_CAPTURE_LIST", str(captured))
    result = run_lizard(tmp_path, ["src/a b.py", "src/é.py"])
    assert captured.read_text(encoding="utf-8").splitlines() == [
        "src/a b.py",
        "src/é.py",
    ]
    assert isinstance(result, list)
    assert any(m.name == "tangled" and m.ccn == 18 for m in result)


def test_run_lizard_returns_failed_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", "/nonexistent")
    result = run_lizard(tmp_path, ["a.py"])
    assert isinstance(result, ToolResult)
    assert result.ok is False
    assert "not found" in result.error


def test_run_lizard_with_no_paths_skips_the_tool(tmp_path: Path) -> None:
    assert run_lizard(tmp_path, []) == []


def test_unbalanced_quote_in_env_is_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", "python3 'oops")
    result = run_tool("AGENT_PRACTICE_SPRAWL_LIZARD", ("lizard",), [], tmp_path, 5)
    assert result.ok is False
    assert result.error == "AGENT_PRACTICE_SPRAWL_LIZARD: invalid command line"


def test_run_lizard_garbage_output_is_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    huge = '1,1,1,0,1,"' + "x" * 140_000 + '"\n'
    for bad in ("1,2,3\n", "x,y\nnot,a,row\n", "name,ccn\nf,1\n", huge):
        garbage = tmp_path / "garbage.csv"
        garbage.write_text(bad, encoding="utf-8")
        monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", FAKE_TOOL)
        monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(garbage))
        result = run_lizard(tmp_path, ["a.py"])
        assert isinstance(result, ToolResult)
        assert result.error == "lizard: unparseable output"


def test_failure_message_on_stdout_is_kept_when_stderr_is_empty(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    script = "import sys; print('bad input file'); sys.exit(2)"
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_LIZARD", f'{sys.executable} -c "{script}"'
    )
    result = run_tool("AGENT_PRACTICE_SPRAWL_LIZARD", ("lizard",), [], tmp_path, 10)
    assert not result.ok
    assert result.error.endswith("exit 2: bad input file")


def test_windows_npx_uses_node_executable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from agent_practice_sprawl.readers import launching, tools

    node = tmp_path / "Node install" / "node.exe"
    npx = node.parent / "node_modules" / "npm" / "bin" / "npx-cli.js"
    npx.parent.mkdir(parents=True)
    npx.touch()
    monkeypatch.setattr(launching.shutil, "which", lambda name: str(node))
    calls: list[list[str]] = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="report", stderr="")

    monkeypatch.setattr(tools.subprocess, "run", run)
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_JSCPD", raising=False)
    with monkeypatch.context() as platform:
        platform.setattr(sys, "platform", "win32")
        result = run_tool(
            "AGENT_PRACTICE_SPRAWL_JSCPD",
            ("npx", "--yes", "jscpd"),
            ["src/a & b.py"],
            tmp_path,
            5,
        )
    assert result.ok
    assert calls == [[str(node), str(npx), "--yes", "jscpd", "src/a & b.py"]]


def test_run_tool_preserves_lf_stdin_and_normalizes_crlf_stdout(tmp_path: Path) -> None:
    code = (
        "import sys;"
        "data = sys.stdin.buffer.read();"
        "assert data == b'a\\nb\\n', repr(data);"
        "sys.stdout.buffer.write(b'ok\\r\\n')"
    )
    result = run_tool(
        "AGENT_PRACTICE_SPRAWL_NO_SUCH_VAR",
        (sys.executable, "-c", code),
        [],
        tmp_path,
        5,
        stdin="a\nb\n",
    )
    assert result.ok
    assert result.stdout == "ok\n"
