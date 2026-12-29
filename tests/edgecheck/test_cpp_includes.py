"""Tests for resolving C++ quoted includes to repo files (plan 2026-12-18 unit U3)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from agent_practice_sprawl.edgecheck.cpp_includes import (
    IncludeEdge,
    QuotedInclude,
    compile_command_dirs,
    resolve_includes,
)

if TYPE_CHECKING:
    from pathlib import Path


def _touch(root: Path, *paths: str) -> None:
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text("", encoding="utf-8")


def _include(path: str, header: str, line: int = 1) -> QuotedInclude:
    return QuotedInclude(path, line, header)


def test_own_folder_comes_first(tmp_path: Path) -> None:
    _touch(tmp_path, "src/a.cpp", "src/a.h", "include/a.h")
    found = resolve_includes(tmp_path, [_include("src/a.cpp", "a.h")], ("include",))
    assert found.edges == (IncludeEdge("src/a.cpp", "src/a.h", 1),)
    assert found.notes == ()


def test_include_dirs_in_order(tmp_path: Path) -> None:
    _touch(tmp_path, "src/a.cpp", "second/x/y.h", "third/x/y.h")
    found = resolve_includes(
        tmp_path, [_include("src/a.cpp", "x/y.h", 4)], ("first", "second", "third")
    )
    assert found.edges == (IncludeEdge("src/a.cpp", "second/x/y.h", 4),)


def test_compile_commands_dirs_come_last(tmp_path: Path) -> None:
    _touch(tmp_path, "src/a.cpp", "gen/z.h", "cfg/z.h")
    commands = [
        {
            "directory": str(tmp_path / "build"),
            "arguments": ["c++", "-I../gen", "a.cpp"],
        },
        {"directory": str(tmp_path), "command": "c++ -I cfg -Igen -c a.cpp"},
    ]
    (tmp_path / "build").mkdir()
    (tmp_path / "build/compile_commands.json").write_text(json.dumps(commands))
    dirs, notes = compile_command_dirs(tmp_path, "build/compile_commands.json")
    assert dirs == ("gen", "cfg")
    assert notes == ()
    found = resolve_includes(
        tmp_path,
        [_include("src/a.cpp", "z.h")],
        ("cfg",),
        "build/compile_commands.json",
    )
    assert found.edges == (IncludeEdge("src/a.cpp", "cfg/z.h", 1),)
    found = resolve_includes(
        tmp_path, [_include("src/a.cpp", "z.h")], (), "build/compile_commands.json"
    )
    assert found.edges == (IncludeEdge("src/a.cpp", "gen/z.h", 1),)


def test_parent_relative_include(tmp_path: Path) -> None:
    _touch(tmp_path, "src/sub/a.cpp", "src/b.h")
    found = resolve_includes(tmp_path, [_include("src/sub/a.cpp", "../b.h")], ())
    assert found.edges == (IncludeEdge("src/sub/a.cpp", "src/b.h", 1),)


def test_unresolved_include_is_a_note(tmp_path: Path) -> None:
    _touch(tmp_path, "src/a.cpp")
    found = resolve_includes(tmp_path, [_include("src/a.cpp", "generated.h", 3)], ())
    assert found.edges == ()
    assert found.notes == (
        'src/a.cpp:3: quoted include "generated.h" resolves to no file; no edge',
    )


def test_header_outside_repo_is_neither_edge_nor_note(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _touch(root, "a.cpp")
    _touch(tmp_path, "outside/o.h")
    found = resolve_includes(root, [_include("a.cpp", "o.h")], ("../outside",))
    assert found.edges == ()
    assert found.notes == ()


def test_bad_compile_commands_is_a_note(tmp_path: Path) -> None:
    assert compile_command_dirs(tmp_path, "missing.json") == (
        (),
        (
            "missing.json: cannot read compile_commands.json; its -I folders are skipped",
        ),
    )
    (tmp_path / "bad.json").write_text("{}")
    assert compile_command_dirs(tmp_path, "bad.json")[1] == (
        "bad.json: compile_commands.json is not a list; its -I folders are skipped",
    )
