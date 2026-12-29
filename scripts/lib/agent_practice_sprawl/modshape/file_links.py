"""Which files of one module join each other through imports, headers and package files."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.modshape.read_imports import used_imports
from agent_practice_sprawl.modshape.startup import has_own_code

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

type Pair = tuple[str, str]
_SURFACE_SUFFIXES: Final = frozenset({".h", ".hh", ".hpp", ".hxx"})


def repo_text(root: Path, path: str) -> str:
    """The text of a repo file, or nothing for a name that is not one."""
    file = root / path
    return file.read_text(encoding="utf-8", errors="replace") if file.is_file() else ""


def is_surface(path: str) -> bool:
    return PurePosixPath(path).name == "__init__.py" or _header(path)


def _header(path: str) -> bool:
    return PurePosixPath(path).suffix in _SURFACE_SUFFIXES


def _reached(path: str, headers: Mapping[str, list[str]]) -> list[str]:
    """Every header ``path`` includes, directly or through another header."""
    found = dict.fromkeys(headers.get(path, ()))
    todo = list(found)
    while todo:
        fresh = [h for h in headers.get(todo.pop(), ()) if h not in found]
        found.update(dict.fromkeys(fresh))
        todo += fresh
    return list(found)


def _header_links(files: list[str], includes: set[Pair]) -> set[Pair]:
    """Link the files that reach the same header through ``includes``."""
    headers: dict[str, list[str]] = {}
    for importer, imported in sorted(includes):
        if _header(imported):
            headers.setdefault(importer, []).append(imported)
    users: dict[str, str] = {}  # The first file that reaches each header.
    links: set[Pair] = set()
    for path in files:
        for header in _reached(path, headers):
            first = users.setdefault(header, path)
            if first != path:
                links.add((first, path))
    return links


def _uses(init: str, path: str, used: frozenset[str]) -> bool:
    """Whether the code of ``init`` reads something it imports from ``path``."""
    file = PurePosixPath(path)
    names = {file.parent.name if file.stem == "__init__" else file.stem}
    folder = PurePosixPath(init).parent
    if file.is_relative_to(folder):
        names.add(file.relative_to(folder).with_suffix("").parts[0])
    return "*" in used or bool(names & used)


def _init_links(own: set[Pair], read: Callable[[str], str]) -> set[Pair]:
    """Link the files on either side of an ``__init__.py`` that has its own code.

    One that no file of the module imports, or that only re-exports names, does
    not show that they belong together. Nor does a name that it only passes on:
    of the files it imports, only those its own code reads are joined.
    """
    links: set[Pair] = set()
    for init in {b for _, b in own if PurePosixPath(b).name == "__init__.py"}:
        if not has_own_code(text := read(init)):
            continue
        used = used_imports(text)
        linked = {a for a, b in own if b == init}
        linked |= {b for a, b in own if a == init and _uses(init, b, used)}
        around = sorted(path for path in linked if not is_surface(path))
        links |= {(around[0], other) for other in around[1:]}
    return links


def own_links(
    files: list[str], own: set[Pair], read: Callable[[str], str]
) -> set[Pair]:
    """Every link between ``files`` that the module makes itself."""
    known = set(files)
    links = {(min(p), max(p)) for p in own | _init_links(own, read) if set(p) <= known}
    return links | _header_links(files, own)
