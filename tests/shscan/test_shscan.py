"""The shell scanner: sources, functions and calls from ``shfmt --to-json``."""

from __future__ import annotations

import json
import shlex
import sys
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.shscan.scan import scan_shell, source_edges
from agent_practice_sprawl.shscan.tree import ShFile, read_tree
from conftest import FIXTURES

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


ROOT = FIXTURES / "shell"
GREET_TEXT = """# Print a greeting.
# Usage: greet_user NAME
greet_user() {
\techo "rm -rf is not called here" # neither is curl
\tlocal stamp
\tstamp=$(date +%s)
\tprintf '%s %s\\n' "$1" "$stamp"
}"""


def _scan(paths: Sequence[str]) -> dict[str, ShFile]:
    scan = scan_shell(ROOT, paths)
    assert not isinstance(scan, ToolResult), scan
    return scan


def _fake_shfmt(tmp_path: Path, body: str) -> str:
    script = tmp_path / "fake_shfmt.py"
    script.write_text(f"import subprocess, sys\n{body}\n", encoding="utf-8")
    return shlex.join([sys.executable, str(script)])


def test_literal_source_resolves() -> None:
    scan = _scan(["main.sh", "posix.sh"])
    assert "lib/greet.sh" in scan["main.sh"].sources
    assert scan["posix.sh"].sources == ("lib/util.sh",)
    assert ("main.sh", "lib/greet.sh") in source_edges(scan)


def test_shellcheck_directive_resolves_computed_path() -> None:
    scan = _scan(["main.sh"])
    assert scan["main.sh"].sources == ("lib/greet.sh", "lib/util.sh")
    assert source_edges(scan) == [
        ("main.sh", "lib/greet.sh"),
        ("main.sh", "lib/util.sh"),
    ]


def test_computed_path_without_directive_is_unresolved_with_line() -> None:
    scan = _scan(["main.sh"])
    assert scan["main.sh"].unresolved == ((10, '"$HERE/lib/$NAME.sh"'),)


def test_function_bytes_cut_exactly() -> None:
    scan = _scan(["lib/greet.sh"])
    data = (ROOT / "lib" / "greet.sh").read_bytes()
    functions = {f.name: f for f in scan["lib/greet.sh"].functions}
    assert list(functions) == ["greet_user", "greet_twice"]
    greet = functions["greet_user"]
    assert data[greet.start : greet.end].decode() == GREET_TEXT
    twice = functions["greet_twice"]
    assert data[twice.start : twice.end].decode().startswith("function greet_twice {")
    assert data[twice.start : twice.end].decode().endswith("}")


def test_calls_skip_strings_and_comments() -> None:
    scan = _scan(["lib/greet.sh"])
    names = {name for name, _line in scan["lib/greet.sh"].calls}
    assert names == {"echo", "date", "printf", "greet_user"}
    assert ("date", 9) in scan["lib/greet.sh"].calls
    assert ("greet_user", 15) in scan["lib/greet.sh"].calls


def test_missing_shfmt_is_tool_unavailable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_SHFMT", "/nonexistent/shfmt")
    scan = scan_shell(ROOT, ["main.sh"])
    assert isinstance(scan, ToolResult)
    assert not scan.ok
    assert "not found" in scan.error
    code = main(["sh-scan", "--root", str(ROOT), "main.sh"])
    assert code == 2
    assert "tool-unavailable" in capsys.readouterr().err


def test_posix_sh_file_scans(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    log = tmp_path / "args.log"
    body = (
        f"open({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
        "sys.exit(subprocess.run(['shfmt', *sys.argv[1:]]).returncode)"
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_SHFMT", _fake_shfmt(tmp_path, body))
    scan = _scan(["posix.sh", "main.sh"])
    assert [f.name for f in scan["posix.sh"].functions] == ["say"]
    assert ("say", 9) in scan["posix.sh"].calls
    assert log.read_text(encoding="utf-8").splitlines() == [
        "--to-json -ln posix",
        "--to-json -ln bash",
    ]


def test_cli_prints_json_and_text(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["sh-scan", "--root", str(ROOT), "--json", "main.sh"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["main.sh"]["sources"] == ["lib/greet.sh", "lib/util.sh"]
    assert out["main.sh"]["unresolved"] == [[10, '"$HERE/lib/$NAME.sh"']]
    assert main(["sh-scan", "--root", str(ROOT), "main.sh"]) == 0
    out = capsys.readouterr().out
    assert "main.sh source lib/greet.sh" in out
    assert 'main.sh:10: warning: unresolved source "$HERE/lib/$NAME.sh"' in out


def test_cli_without_paths_scans_every_shell_file(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main(["sh-scan", "--root", str(ROOT), "--json"])
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert sorted(out) == ["lib/greet.sh", "lib/util.sh", "main.sh", "posix.sh"]


def test_unparseable_file_is_kept_with_its_error(tmp_path: Path) -> None:
    (tmp_path / "bad.sh").write_text("#!/bin/sh\nx=(1 2)\n", encoding="utf-8")
    (tmp_path / "good.sh").write_bytes(b"#!/bin/sh\n# caf\xff\nf() {\n\techo\n}\n")
    scan = scan_shell(tmp_path, ["bad.sh", "good.sh"])
    assert not isinstance(scan, ToolResult), scan
    assert "arrays are a bash" in scan["bad.sh"].error
    assert scan["bad.sh"].functions == ()
    assert scan["good.sh"].error == ""
    (only,) = scan["good.sh"].functions
    data = (tmp_path / "good.sh").read_bytes()
    assert data[only.start : only.end] == b"# caf\xff\nf() {\n\techo\n}"


def test_tool_that_exits_1_without_a_parse_error_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    body = "sys.stderr.write('mise ERROR cannot fetch shfmt\\n'); sys.exit(1)"
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_SHFMT", _fake_shfmt(tmp_path, body))
    scan = scan_shell(ROOT, ["main.sh"])
    assert isinstance(scan, ToolResult)
    assert "mise ERROR cannot fetch shfmt" in scan.error
    assert main(["sh-scan", "--root", str(ROOT), "main.sh"]) == 2
    assert "tool-unavailable" in capsys.readouterr().err


def test_tool_noise_on_stderr_stays_out_of_the_json(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    body = (
        "sys.stderr.write('mise WARN noise\\n'); sys.stderr.flush()\n"
        "sys.exit(subprocess.run(['shfmt', *sys.argv[1:]]).returncode)"
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_SHFMT", _fake_shfmt(tmp_path, body))
    scan = _scan(["main.sh"])
    assert scan["main.sh"].sources == ("lib/greet.sh", "lib/util.sh")


def test_source_resolves_from_root_then_script_dir(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    for name in ("both.sh", "sub/both.sh", "sub/own.sh"):
        (tmp_path / name).write_text("#!/bin/bash\n", encoding="utf-8")
    (tmp_path / "sub" / "main.sh").write_text(
        "#!/bin/bash\n"
        ". both.sh\n"
        ". own.sh\n"
        "# shellcheck source=SCRIPTDIR/both.sh\n"
        'source "$DIR/both.sh"\n',
        encoding="utf-8",
    )
    scan = scan_shell(tmp_path, ["sub/main.sh"])
    assert not isinstance(scan, ToolResult), scan
    assert scan["sub/main.sh"].sources == ("both.sh", "sub/own.sh", "sub/both.sh")
    assert scan["sub/main.sh"].unresolved == ()


def test_missing_path_is_an_error_for_that_path() -> None:
    scan = _scan(["no-such.sh", "posix.sh"])
    assert "cannot read" in scan["no-such.sh"].error
    assert scan["posix.sh"].error == ""


def test_function_without_a_name_is_unreadable() -> None:
    position = {"Offset": 0, "Line": 1, "Col": 1}
    cmd = {"Type": "FuncDecl", "Pos": position, "End": position}
    stmt = {"Pos": position, "End": position, "Cmd": cmd}
    with pytest.raises(ValueError, match="Name"):
        read_tree("x.sh", b"", {"Stmts": [stmt]}, lambda _target: None)


def test_binary_source_directive_reaches_only_first_operand(tmp_path: Path) -> None:
    (tmp_path / "hook_lib.sh").touch()
    (tmp_path / "main.sh").write_text(
        "# shellcheck source=hook_lib.sh\n"
        'source "$here/lib.sh" || exit 0\n'
        "# shellcheck source=hook_lib.sh\n"
        '. "$here/lib.sh" && true || source "$other"\n'
        "# shellcheck source=hook_lib.sh\n"
        'true && source "$next"\n'
        "# shellcheck source=hook_lib.sh\n"
        '(source "$nested") || exit 0\n',
        encoding="utf-8",
    )
    scan = scan_shell(tmp_path, ["main.sh"])
    assert not isinstance(scan, ToolResult), scan
    assert scan["main.sh"].sources == ("hook_lib.sh", "hook_lib.sh")
    assert scan["main.sh"].unresolved == (
        (4, '"$other"'),
        (6, '"$next"'),
        (8, '"$nested"'),
    )


def test_a_directive_above_a_condition_reaches_its_source(tmp_path: Path) -> None:
    (tmp_path / "lib.sh").touch()
    directive = "# shellcheck source=lib.sh\n"
    (tmp_path / "main.sh").write_text(
        f'{directive}if ! . "$a"; then exit 1; fi\n'
        f'{directive}if source "$b" && true; then :; fi\n'
        f'{directive}until . "$c"; do sleep 1; done\n'
        f'{directive}if true; then . "$body"; fi\n'
        f'{directive}if [ -f "$d" ] && . "$second"; then :; fi\n'
        'if ! . "$bare"; then exit 1; fi\n'
        '# Load the library.\nif ! . "$told"; then exit 1; fi\n',
        encoding="utf-8",
    )
    scan = scan_shell(tmp_path, ["main.sh"])
    assert not isinstance(scan, ToolResult), scan
    assert scan["main.sh"].sources == ("lib.sh", "lib.sh", "lib.sh")
    assert [text for _, text in scan["main.sh"].unresolved] == [
        '"$body"',
        '"$second"',
        '"$bare"',
        '"$told"',
    ]


def test_directive_outside_repo_is_neither_edge_nor_gap(tmp_path: Path) -> None:
    outside = tmp_path / "host" / "managed-install.sh"
    outside.parent.mkdir()
    outside.touch()
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "install.sh").write_text(
        f"# shellcheck source={outside}\n"
        'source "$LIB/managed-install.sh"\n'
        f"source {outside}\n"
        "# shellcheck source=/no/such/dir/x.sh\n"
        'source "$LIB/x.sh"\n'
        'source "$LIB/y.sh"\n',
        encoding="utf-8",
    )
    scan = scan_shell(repo, ["install.sh"])
    assert not isinstance(scan, ToolResult), scan
    assert scan["install.sh"].sources == ()
    assert scan["install.sh"].unresolved == (
        (5, '"$LIB/x.sh"'),
        (6, '"$LIB/y.sh"'),
    )
