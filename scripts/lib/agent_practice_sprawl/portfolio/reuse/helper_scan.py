"""Scan several repos for helper functions."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.inspect.architecture import Definition, definitions
from agent_practice_sprawl.portfolio.reuse.helper_groups import (
    HelperGroup,
    helper_groups,
)
from agent_practice_sprawl.readers.astgrep import run_astgrep
from agent_practice_sprawl.readers.capabilities import RULES_DIR
from agent_practice_sprawl.readers.tool_result import ToolResult

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.portfolio.tools.farm import Farm
    from agent_practice_sprawl.readers.matches import Match
CHUNK_FILES: Final = 500
PURPOSE_SGCONFIG: Final = RULES_DIR / "purpose" / "sgconfig.yml"
PURPOSE_PREFIX: Final = "purpose-"
PURPOSE_SUFFIXES: Final = (".py",)

DEFAULT_IGNORE: Final = frozenset(
    {"main", "run", "load", "save", "init", "setup", "parse", "test", "get", "set"}
    | {"read", "write", "close", "update", "wrapper", "inner", "helper", "handler"}
    | {"callback", "cli", "build", "render", "format", "check", "validate"}
    | {"process", "execute", "start", "stop", "reset", "clear", "create", "delete"}
    | {"apply", "convert", "to_dict", "from_dict", "name", "value"}
)
"""Normalized names too common to say anything."""


@dataclass(frozen=True)
class Unavailable:
    repo: str
    tool: str
    error: str


@dataclass(frozen=True)
class HelperScan:
    groups: list[HelperGroup]
    unavailable: list[Unavailable]


def _files_by_repo(farm: Farm) -> dict[str, list[str]]:
    files: dict[str, list[str]] = {}
    for repo, path in farm.index.values():
        files.setdefault(repo, []).append(path)
    return {repo: sorted(paths) for repo, paths in files.items()}


def _qualified(repo: str, matches: list[Match]) -> list[Match]:
    return [
        replace(m, path=f"{repo}/{m.path}")
        for m in matches
        if m.rule.startswith(PURPOSE_PREFIX)
    ]


def _definitions_in_chunks(
    root: Path, files: list[str], repo: str
) -> list[Definition] | ToolResult:
    """``definitions`` over ``CHUNK_FILES`` files at a time; a failed chunk fails the repo."""
    found: list[Definition] = []
    for start in range(0, len(files), CHUNK_FILES):
        chunk = definitions(root, files[start : start + CHUNK_FILES], repo)
        if isinstance(chunk, ToolResult):
            return chunk
        found.extend(chunk)
    return found


def scan_helpers(
    farm: Farm,
    dest: Path,
    ignore: frozenset[str] = DEFAULT_IGNORE,
    config: Path = PURPOSE_SGCONFIG,
) -> HelperScan:
    """Find definitions and purpose matches in each repo's farm folder, then group them.

    A failed tool leaves the repo out of that part of the result and names it
    in ``unavailable``. ``dest`` is the folder ``build_farm`` filled.
    """
    defs: list[Definition] = []
    purposes: list[Match] = []
    unavailable: list[Unavailable] = []
    for repo, files in _files_by_repo(farm).items():
        root = dest.resolve() / repo
        found = _definitions_in_chunks(root, files, repo)
        if isinstance(found, ToolResult):
            unavailable.append(Unavailable(repo, "symbols", found.error))
            continue
        defs.extend(found)
        python = [f for f in files if f.endswith(PURPOSE_SUFFIXES)]
        matched = run_astgrep(root, python, config)
        if isinstance(matched, ToolResult):
            unavailable.append(Unavailable(repo, "ast-grep", matched.error))
            continue
        purposes.extend(_qualified(repo, matched))
    return HelperScan(helper_groups(defs, purposes, ignore), unavailable)
