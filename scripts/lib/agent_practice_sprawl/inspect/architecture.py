"""Architecture leftovers: v2 pairs, and shims or re-export modules.

``definitions`` lists the functions, methods and classes of the source files,
from universal-ctags when ``ctags --version`` reports Universal Ctags, and
otherwise from tree-sitter-language-pack through ``uv run --with``. The BSD
ctags shipped with macOS is not universal-ctags, so it is ignored.
``AGENT_PRACTICE_SPRAWL_SYMBOLS=ctags`` or ``tree-sitter`` forces one; any other value
is a failure. Plan 4 reuses it. ``leftovers.leftover_counts`` fills the sections ``arch-version-pair`` (see
``version_pairs``), ``arch-dead-shim`` and ``arch-shim`` (see ``shim_modules``).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl import root as tool_root
from agent_practice_sprawl.files import relative_posix
from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.readers.launching import platform_argv
from agent_practice_sprawl.readers.tool_result import ToolResult, failed, parse_output
from agent_practice_sprawl.readers.tools import run_tool

if TYPE_CHECKING:
    from collections.abc import Sequence

type Kind = Literal["function", "method", "class"]

SYMBOLS_ENV: Final = "AGENT_PRACTICE_SPRAWL_SYMBOLS"
CTAGS_ENV: Final = "AGENT_PRACTICE_SPRAWL_CTAGS"
CTAGS_DEFAULT: Final = ("ctags",)
CTAGS_ARGS: Final = (
    "--output-format=json",
    "--fields=+nKlS",
    "--map-TypeScript=+.tsx",
    "-f",
    "-",
)
TREE_SITTER_ENV: Final = "AGENT_PRACTICE_SPRAWL_TREE_SITTER"
SYMBOLS_DUMP: Final = tool_root.TOOL_ROOT / "tools" / "symbols_dump.py"
TREE_SITTER_DEFAULT: Final = (
    "uv",
    "run",
    "--no-project",
    "--with",
    "tree-sitter-language-pack==1.25.2",
    "python",
    str(SYMBOLS_DUMP),
)
SYMBOLS_TIMEOUT: Final = 30.0
SYMBOLS_UNPARSEABLE: Final = "symbols: unparseable output"
KINDS: Final[dict[str, Kind]] = {
    "function": "function",
    "method": "method",
    "class": "class",
}
"""Tag kind -> kept kind."""
SYMBOL_TOOLS: Final = ("ctags", "tree-sitter")
CTAGS_LANGUAGES: Final = frozenset({"Python", "TypeScript", "JavaScript", "Rust"})
"""ctags' ``language`` values that are kept. ``tools/symbols_dump.py`` writes
no language; it reads only these languages."""
WARM_TIMEOUT: Final = 300.0
COLD_CACHE: Final = "grammars not cached"
"""What ``tools/symbols_dump.py`` prints when a grammar download fails."""
WARM_COMMAND: Final = f"{tool_root.SHIM} warm"
_CTAGS_PROBE_TIMEOUT: Final = 5.0
_UNIVERSAL_CTAGS: dict[str, bool] = {}

VERSION_PAIR: Final = "arch-version-pair"
DEAD_SHIM: Final = "arch-dead-shim"
SHIM: Final = "arch-shim"
ARCH_SECTIONS: Final = (VERSION_PAIR, DEAD_SHIM, SHIM)
SINGLE_IMPL: Final = "arch-single-impl"
PASSTHROUGH: Final = "arch-passthrough"
MIDDLE_MAN: Final = "arch-middle-man"
STRUCTURE_SECTIONS: Final = (SINGLE_IMPL, PASSTHROUGH, MIDDLE_MAN)
"""Sections of ``structure.structure_counts``: abstractions with one
implementation, pass-through functions per file, and middle-man classes."""
REPEATED_LITERAL: Final = "arch-repeated-literal"
LITERAL_SECTIONS: Final = (REPEATED_LITERAL,)
"""Section of ``literals.literal_counts``: values written in 2 or more files."""
PAIR_CALLERS_KEY: Final = "arch-version-pair-callers"
"""Extra key: every live pair's identity -> the old side's caller count."""
PAIR_NEW_KEY: Final = "arch-version-pair-new"
"""Extra key: every live pair's identity -> the newer side, for the detail."""


@dataclass(frozen=True)
class Definition:
    """One function, method or class. ``line`` is 1-based."""

    repo: str
    path: str
    name: str
    kind: Kind
    line: int


def _kind(raw: dict[str, object]) -> Kind | None:
    """The kept kind; ctags' Python methods are ``member`` tags."""
    kind, language = raw.get("kind"), raw.get("language")
    if language is not None and language not in CTAGS_LANGUAGES:
        return None
    if kind == "member" and language == "Python":
        return "method"
    return KINDS.get(kind) if isinstance(kind, str) else None


def _tag(raw: object, repo: str, root: Path) -> Definition | None:
    if not is_object(raw) or raw.get("_type", "tag") != "tag":
        return None
    name, path, line = raw.get("name"), raw.get("path"), raw.get("line")
    kind = _kind(raw)
    if not isinstance(name, str) or not isinstance(path, str) or kind is None:
        return None
    if not isinstance(line, int) or isinstance(line, bool):
        return None
    where = relative_posix(path, root).removeprefix("./")
    return Definition(repo=repo, path=where, name=name, kind=kind, line=line)


def parse_tags(text: str, repo: str, root: Path) -> list[Definition]:
    """Parse JSON lines from ctags or ``tools/symbols_dump.py``.

    Tags of other kinds and ctags' non-tag lines are skipped. Raises
    ``ValueError`` on a line that is not JSON.
    """
    found = (_tag(json.loads(line), repo, root) for line in text.splitlines() if line)
    return [d for d in found if d is not None]


def _universal_ctags(path: str) -> bool:
    """Whether ``path`` is universal-ctags, which is the only ctags that emits JSON."""
    known = _UNIVERSAL_CTAGS.get(path)
    if known is not None:
        return known
    command = platform_argv([path, "--version"])
    try:
        done = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=_CTAGS_PROBE_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    known = "Universal Ctags" in f"{done.stdout}\n{done.stderr}"
    _UNIVERSAL_CTAGS[path] = known
    return known


def _ctags_on_path() -> str | None:
    """``ctags`` from PATH, including an extensionless Windows file."""
    if sys.platform != "win32":
        return shutil.which("ctags")
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not directory:
            continue
        found = shutil.which("ctags", path=directory)
        if found is not None:
            return found
        candidate = Path(directory) / "ctags"
        if candidate.is_file():
            return str(candidate)
    return None


def _universal_ctags_on_path() -> bool:
    found = _ctags_on_path()
    return found is not None and _universal_ctags(found)


def definitions(
    root: Path, files: Sequence[str], repo: str
) -> list[Definition] | ToolResult:
    """Return the functions, methods and classes in ``files``.

    Paths are passed as ``./<path>`` so none reads as an option. No files
    gives no definitions without running a tool. A ``AGENT_PRACTICE_SPRAWL_SYMBOLS``
    other than ``ctags`` or ``tree-sitter`` is a failure.
    """
    forced = os.getenv(SYMBOLS_ENV, "")
    if forced and forced not in SYMBOL_TOOLS:
        return failed(f"{SYMBOLS_ENV}={forced!r}: use ctags or tree-sitter")
    if not files:
        return []
    paths = [f"./{path}" for path in files]
    if forced == "ctags" or (not forced and _universal_ctags_on_path()):
        result = run_tool(
            CTAGS_ENV, CTAGS_DEFAULT, [*CTAGS_ARGS, *paths], root, SYMBOLS_TIMEOUT
        )
    else:
        result = run_tool(
            TREE_SITTER_ENV, TREE_SITTER_DEFAULT, paths, root, SYMBOLS_TIMEOUT
        )
    if not result.ok and COLD_CACHE in result.error:
        return failed(
            f"tree-sitter {COLD_CACHE} and the download failed; run {WARM_COMMAND}"
        )
    return parse_output(
        result, lambda text: parse_tags(text, repo, root.resolve()), SYMBOLS_UNPARSEABLE
    )


def warm_symbols(root: Path) -> ToolResult:
    """Download the tree-sitter grammars ``definitions`` needs into the cache."""
    return run_tool(
        TREE_SITTER_ENV, TREE_SITTER_DEFAULT, ["--warm"], root, WARM_TIMEOUT
    )
