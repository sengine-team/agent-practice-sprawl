"""Scan shell scripts with ``shfmt --to-json``: what each sources, defines and calls.

In shell a module is a sourced library file, and its interface is the functions
it defines. ``agent-practice-sprawl sh-scan`` prints a scan; the boundary checks read
``source_edges``.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import replace
from functools import partial
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import listed_files
from agent_practice_sprawl.readers.tool_result import ToolResult, failed, parse_text
from agent_practice_sprawl.readers.tools import run_tool
from agent_practice_sprawl.shscan.tree import ShFile, read_tree

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

ENV_VAR: Final = "AGENT_PRACTICE_SPRAWL_SHFMT"
PINNED: Final = ("mise", "x", "shfmt@3.14.1", "--", "shfmt")
"""The command when no ``shfmt`` is on ``PATH``."""
TIMEOUT: Final = 30.0
SHELL_SUFFIXES: Final = frozenset({".sh", ".bash"})
POSIX_SHELLS: Final = frozenset({"sh", "dash", "ash"})
SHELLS: Final = POSIX_SHELLS | {"bash"}
SHEBANG_BYTES: Final = 256
PARSE_ERROR: Final = 1
"""shfmt's exit code for a script it cannot parse, or for its own failure."""
SHFMT_ERROR: Final = re.compile(r"^\d+:\d+: .*$", re.MULTILINE)
"""How shfmt reports a parse error on stdin: ``line:col: message``."""
SCRIPTDIR: Final = "SCRIPTDIR/"
MAX_DETAIL: Final = 200
UNRESOLVED_KEY: Final = "graph_unresolved_shell"
"""Extra key. Maps ``path:line`` to each shell ``source`` the scan could not
resolve. Present only when some are."""


def _inside(base: Path, path: Path) -> str | None:
    """``path`` as a repo-relative path when it is a file under ``base``.

    A file outside ``base`` comes back as its absolute path, which
    ``_parsed`` drops: it is found, so not a graph gap, but not in the repo.
    """
    path = path.resolve()
    if not path.is_file():
        return None
    if not path.is_relative_to(base):
        return path.as_posix()
    return path.relative_to(base).as_posix()


def _resolve(base: Path, script_dir: Path, target: str) -> str | None:
    """Resolve a sourced path from the repo root, then the script's folder.

    A leading ``SCRIPTDIR/``, as in shellcheck's directives, means the
    script's folder only.
    """
    if not target:
        return None
    if target.startswith(SCRIPTDIR):
        return _inside(base, script_dir / target.removeprefix(SCRIPTDIR))
    return _inside(base, base / target) or _inside(base, script_dir / target)


def _parsed(root: Path, path: str, data: bytes, text: str) -> ShFile:
    """Read one script's tree. A source found outside the repo is left out of
    both ``sources`` and ``unresolved``: the graph covers the repo only."""
    base = root.resolve()
    script_dir = (base / path).parent
    found = read_tree(path, data, json.loads(text), partial(_resolve, base, script_dir))
    inside = tuple(s for s in found.sources if not PurePosixPath(s).is_absolute())
    return replace(found, sources=inside)


def interpreter(head: bytes) -> str | None:
    """The shell a ``#!`` line names, through ``env`` too."""
    if not head.startswith(b"#!"):
        return None
    words = head[2:].decode(errors="replace").split()
    if words and PurePosixPath(words[0]).name == "env":
        words = [word for word in words[1:] if not word.startswith("-")]
    return PurePosixPath(words[0]).name if words else None


def _dialect(data: bytes) -> str:
    first = data.split(b"\n", 1)[0]
    return "posix" if interpreter(first) in POSIX_SHELLS else "bash"


def _default_command() -> tuple[str, ...]:
    return ("shfmt",) if shutil.which("shfmt") else PINNED


def _scan_one(root: Path, command: tuple[str, ...], path: str) -> ShFile | ToolResult:
    try:
        data = (root / path).read_bytes()
    except OSError as error:
        return ShFile(path, (), (), (), (), error=f"cannot read: {error.strerror}")
    result = run_tool(
        ENV_VAR,
        command,
        ["--to-json", "-ln", _dialect(data)],
        root,
        TIMEOUT,
        # surrogateescape keeps one character per bad byte, and the
        # encoder turns each into one "?", so byte offsets still match.
        stdin=data.decode(errors="surrogateescape"),
        ok_codes=(0, PARSE_ERROR),
    )
    if not result.ok:
        return failed(f"{path}: {result.error}")
    if result.returncode == PARSE_ERROR:
        match = SHFMT_ERROR.search(result.stderr)
        if match is None:
            detail = " ".join(result.stderr.split())[:MAX_DETAIL]
            return failed(f"{path}: {command[0]}: exit {PARSE_ERROR}: {detail}")
        return ShFile(path, (), (), (), (), error=match.group(0).strip())
    return parse_text(
        result.stdout,
        partial(_parsed, root, path, data),
        f"{path}: shfmt printed JSON agent-practice-sprawl cannot read",
        (ValueError, IndexError),
    )


def scan_shell(root: Path, paths: Sequence[str]) -> dict[str, ShFile] | ToolResult:
    """Scan each repo-relative path with ``shfmt --to-json``.

    A ``source`` or ``.`` whose path is literal, or has a ``# shellcheck
    source=`` directive above it, resolves from the repo root, then from the
    script's folder. One that names an existing file outside the repo is left
    out of both ``sources`` and ``unresolved``; any other goes in
    ``unresolved`` with its line.
    ``AGENT_PRACTICE_SPRAWL_SHFMT`` replaces the command. A missing or failing ``shfmt``
    gives a failed ``ToolResult``. A script shfmt cannot parse, or a path that
    cannot be read, gives an ``ShFile`` with only its ``error`` set; callers
    must report those files, since their empty tuples are not a clean result.
    """
    command = _default_command()
    scanned: dict[str, ShFile] = {}
    for path in paths:
        found = _scan_one(root, command, path)
        if isinstance(found, ToolResult):
            return found
        scanned[path] = found
    return scanned


def source_edges(scan: Mapping[str, ShFile]) -> list[tuple[str, str]]:
    """Each ``(script, sourced file)`` pair, sorted."""
    return sorted({(path, s) for path, file in scan.items() for s in file.sources})


def shell_files(root: Path, paths: Sequence[str] | None = None) -> list[str]:
    """Those of ``paths`` with a shell suffix, or no suffix and a shell ``#!`` line.

    Without ``paths``, every listed file of the repo is looked at.
    """
    chosen: list[str] = []
    for path in listed_files(root) if paths is None else paths:
        suffix = PurePosixPath(path).suffix
        if suffix in SHELL_SUFFIXES:
            chosen.append(path)
        elif not suffix:
            with (root / path).open("rb") as handle:
                head = handle.readline(SHEBANG_BYTES)
            if interpreter(head) in SHELLS:
                chosen.append(path)
    return chosen


def unresolved_sources(scan: Mapping[str, ShFile]) -> dict[str, str]:
    """Each unresolved ``source`` as ``path:line`` to a one-line detail.

    The boundary check follows only resolved sources, so each of these is a
    gap in the shell graph.
    """
    return {
        f"{path}:{line}": (
            f"unresolved shell source {text}; its edge is not in the graph. "
            "Add a # shellcheck source= directive"
        )
        for path, file in sorted(scan.items())
        for line, text in file.unresolved
    }
