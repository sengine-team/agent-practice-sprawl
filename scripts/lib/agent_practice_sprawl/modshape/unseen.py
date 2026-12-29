"""Links between Python files that the import graph cannot give.

The graph stops at an ``__init__.py``: a file that imports a name the package
passes on is linked to the package file and not to the file that defines the
name. It also reads ``import helper`` as an outside package, while a script
started by its path finds ``helper.py`` beside it.
"""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.modshape.read_imports import (
    FromImport,
    from_imports,
    imports_of,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Iterator

    from agent_practice_sprawl.modshape.fan import Edge

PACKAGE_FILE: Final = "__init__.py"


@dataclass(frozen=True)
class Link:
    """One file using another, in the shape of a graph edge."""

    importer: str
    imported: str


def _dotted(path: str) -> PurePosixPath:
    file = PurePosixPath(path)
    return file.parent if file.name == PACKAGE_FILE else file.with_suffix("")


class _Imports:
    """The ``from`` imports of each file, read once."""

    def __init__(self, edges: Iterable[Edge], read: Callable[[str], str]) -> None:
        self._read: Callable[[str], str] = read
        self._names: dict[str, list[FromImport]] = {}
        self._used: dict[str, list[str]] = {}
        for edge in edges:
            self._used.setdefault(edge.importer, []).append(edge.imported)

    def names(self, path: str) -> list[FromImport]:
        if path not in self._names:
            self._names[path] = from_imports(self._read(path))
        return self._names[path]

    def origin(self, package: str, name: str, seen: frozenset[str]) -> str | None:
        """The file from which the ``__init__.py`` at ``package`` takes ``name``."""
        sources = [
            (used, item.name)
            for item in self.names(package)
            for used in self._used.get(package, ())
            if item.bound == name and item.module_is(_dotted(used), package)
        ]
        if not sources or package in seen:
            return None
        used, inner = sources[0]
        if PurePosixPath(used).name != PACKAGE_FILE:
            return used
        return self.origin(used, inner, seen | {package})


def _packages_over(edges: Collection[Edge], files: Collection[str]) -> set[str]:
    """The ``__init__.py`` files that import one of ``files``, or another such file."""
    inner = [e for e in edges if PurePosixPath(e.importer).name == PACKAGE_FILE]
    found: set[str] = set()
    fresh = {e.importer for e in inner if e.imported in files}
    while fresh:
        found |= fresh
        fresh = {e.importer for e in inner if e.imported in fresh} - found
    return found


def facade_links(
    edges: Collection[Edge], files: Collection[str], read: Callable[[str], str]
) -> Iterator[Link]:
    """A link to each of ``files`` that an importer reaches through an ``__init__.py``."""
    imports = _Imports(edges, read)
    packages = _packages_over(edges, files)
    for edge in (e for e in edges if e.imported in packages):
        for item in imports.names(edge.importer):
            if item.module_is(_dotted(edge.imported), edge.importer):
                found = imports.origin(edge.imported, item.name, frozenset())
                if found and found in files:
                    yield Link(edge.importer, found)


def _bare_names(text: str) -> set[str]:
    """The first part of every absolute import in ``text``."""
    found: set[str] = set()
    for node in imports_of(text):
        if isinstance(node, ast.Import):
            found.update(item.name.partition(".")[0] for item in node.names)
        elif node.module and not node.level:
            found.add(node.module.partition(".")[0])
    return found


def sibling_links(files: Collection[str], read: Callable[[str], str]) -> Iterator[Link]:
    """A link from each of ``files`` to one beside it that it imports by its bare name."""
    for path in files:
        for name in _bare_names(read(path)) if path.endswith(".py") else ():
            beside = PurePosixPath(path).with_name(f"{name}.py").as_posix()
            if beside in files and name not in sys.stdlib_module_names:
                yield Link(path, beside)
