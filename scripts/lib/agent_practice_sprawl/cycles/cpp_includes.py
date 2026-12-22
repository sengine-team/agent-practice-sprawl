"""Resolve C++ quoted includes to repo files.

Each quoted include, an ``import-cpp-local`` match given as a ``QuotedInclude``,
is looked up in the including file's own
folder, then in each ``[graph] cpp_include_dirs`` folder, then in each ``-I``
folder of the ``compile_commands.json`` that ``[graph] cpp_compile_commands``
names. The first file that exists wins. A header found outside the repo is
neither an edge nor a note. A header found nowhere becomes an info note, never
a failure, since generated headers often do not exist before a build.
"""

from __future__ import annotations

import json
import os
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence

LOCAL_RULE: Final = "import-cpp-local"
_INCLUDE_FLAG: Final = "-I"


@dataclass(frozen=True)
class QuotedInclude:
    """One ``#include "header"`` in ``path`` at 1-based ``line``.

    The caller builds it from an ``import-cpp-local`` match: its path, line
    and ``M`` capture.
    """

    path: str
    line: int
    header: str


@dataclass(frozen=True)
class IncludeEdge:
    """One quoted include resolved to a repo file; paths are repo-relative POSIX."""

    source: str
    target: str
    line: int


@dataclass(frozen=True)
class CppIncludes:
    """The resolved edges, and info notes for graph-notes."""

    edges: tuple[IncludeEdge, ...]
    notes: tuple[str, ...]


def _flag_dirs(arguments: Sequence[str]) -> Iterator[str]:
    """The folders of every ``-I dir`` and ``-Idir`` argument, in order."""
    take_next = False
    for argument in arguments:
        if take_next:
            yield argument
            take_next = False
        elif argument == _INCLUDE_FLAG:
            take_next = True
        elif argument.startswith(_INCLUDE_FLAG):
            yield argument[len(_INCLUDE_FLAG) :]


def _arguments(entry: dict[str, object]) -> list[str]:
    arguments = entry.get("arguments")
    if isinstance(arguments, list):
        return [a for a in cast("list[object]", arguments) if isinstance(a, str)]
    command = entry.get("command")
    if isinstance(command, str):
        try:
            return shlex.split(command)
        except ValueError:
            return []
    return []


def _relative(path: Path, root: Path) -> str | None:
    """``path`` as repo-relative POSIX, or ``None`` when it is outside ``root``."""
    try:
        return Path(os.path.normpath(path)).relative_to(root).as_posix()
    except ValueError:
        return None


def compile_command_dirs(
    root: Path, name: str
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The ``-I`` folders of a ``compile_commands.json``, and notes about reading it.

    Each folder is relative to its entry's ``directory``. A folder under the
    repo is returned repo-relative; one outside it stays absolute. Duplicates
    keep their first position.
    """
    root = Path(os.path.normpath(root.absolute()))
    path = root / name
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return (), (
            f"{name}: cannot read compile_commands.json; its -I folders are skipped",
        )
    if not isinstance(data, list):
        return (), (
            f"{name}: compile_commands.json is not a list; its -I folders are skipped",
        )
    dirs: dict[str, None] = {}
    for item in cast("list[object]", data):
        if not isinstance(item, dict):
            continue
        entry = cast("dict[str, object]", item)
        base = entry.get("directory")
        directory = root / base if isinstance(base, str) else path.parent
        for flag_dir in _flag_dirs(_arguments(entry)):
            folder = Path(os.path.normpath(directory / flag_dir))
            dirs.setdefault(_relative(folder, root) or folder.as_posix(), None)
    return tuple(dirs), ()


def _find(header: str, folders: Iterable[Path]) -> Path | None:
    for folder in folders:
        candidate = Path(os.path.normpath(folder / header))
        if candidate.is_file():
            return candidate
    return None


def resolve_includes(
    root: Path,
    includes: Iterable[QuotedInclude],
    include_dirs: Sequence[str],
    compile_commands: str | None = None,
) -> CppIncludes:
    """Resolve every quoted include to a repo file, with notes for the rest."""
    root = Path(os.path.normpath(root.absolute()))
    notes: list[str] = []
    extra: tuple[str, ...] = ()
    if compile_commands is not None:
        extra, notes_read = compile_command_dirs(root, compile_commands)
        notes += notes_read
    search = [root / folder for folder in (*include_dirs, *extra)]
    edges: list[IncludeEdge] = []
    for include in includes:
        found = _find(include.header, [(root / include.path).parent, *search])
        if found is None:
            notes.append(
                f'{include.path}:{include.line}: quoted include "{include.header}"'
                " resolves to no file; no edge"
            )
            continue
        target = _relative(found, root)
        if target is not None:
            edges.append(IncludeEdge(include.path, target, include.line))
    return CppIncludes(tuple(edges), tuple(notes))
