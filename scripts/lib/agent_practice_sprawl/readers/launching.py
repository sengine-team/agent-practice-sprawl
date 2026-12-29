"""Turn a tool command into an argv this platform can start."""

from __future__ import annotations

import os
import shlex
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from agent_practice_sprawl.readers.tool_result import ToolResult, failure
from agent_practice_sprawl.userdirs import path_entries

if TYPE_CHECKING:
    from collections.abc import Sequence


def _windows_npx() -> list[str] | None:
    if (node := shutil.which("node.exe")) is None:
        return None
    script = Path(node).parent / "node_modules" / "npm" / "bin" / "npx-cli.js"
    return [node, str(script)] if script.is_file() else None


def find_launcher(env_var: str, default: tuple[str, ...]) -> Sequence[str] | ToolResult:
    try:
        words = shlex.split(os.getenv(env_var, ""), posix=sys.platform != "win32")
        override = (
            [
                w[1:-1] if len(w) > 1 and w[0] == w[-1] and w[0] in "\"'" else w
                for w in words
            ]
            if sys.platform == "win32"
            else words
        )
    except ValueError:
        return failure(f"{env_var}: invalid command line")
    if override:
        return override
    if sys.platform != "win32" or default[0] != "npx":
        return default
    npx = _windows_npx()
    if npx is None:
        return failure("npx: install Node.js with npm beside node.exe")
    # Keep repository paths out of cmd.exe's batch argument parser.
    return [*npx, *default[1:]]


def _shebang_interpreter(path: Path) -> list[str] | None:
    try:
        with path.open("rb") as handle:
            head = handle.readline(256)
    except OSError:
        head = b""
    decoded = head[2:].decode("utf-8", "replace").strip().split()
    words = decoded if head.startswith(b"#!") else []
    if words and Path(words[0]).name == "env":
        words = words[1:]
        while words and words[0].startswith("-"):
            words = words[1:]
    program = words[0] if words else ""
    if program and not Path(program).is_file():
        python = Path(program).name.startswith("python")
        program = sys.executable if python else shutil.which(Path(program).name) or ""
    return [program, *words[1:]] if program else None


def _script_file(program: str) -> Path | None:
    direct = Path(program)
    if direct.is_file() or program != direct.name:
        return direct if direct.is_file() else None
    for directory in path_entries():
        if (Path(directory) / program).is_file():
            return Path(directory) / program
    return None


def _windows_argv(command: Sequence[str]) -> list[str]:
    script = _script_file(command[0]) if command else None
    interpreter = None if script is None else _shebang_interpreter(script)
    if script is None or interpreter is None:
        return list(command)
    return [*interpreter, str(script), *command[1:]]


def platform_argv(command: Sequence[str]) -> list[str]:
    return _windows_argv(command) if sys.platform == "win32" else list(command)
