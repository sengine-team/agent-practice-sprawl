"""Which Python package owns each file."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence


def is_under(path: str, folder: str) -> bool:
    return folder == "." or path.startswith(f"{folder}/")


class Package(NamedTuple):
    """A top-level Python package: its import root and its name."""

    source_root: str
    name: str


class _InitCache:
    """Answers whether a repo folder is a Python package folder, with caching."""

    def __init__(self, root: Path) -> None:
        self._root: Path = root
        self._seen: dict[tuple[str, ...], bool] = {}

    def is_package(self, parts: tuple[str, ...]) -> bool:
        """True when the folder has an ``__init__.py`` and an importable name."""
        found = self._seen.get(parts)
        if found is None:
            found = (
                bool(parts)
                and parts[-1].isidentifier()
                and (self._root.joinpath(*parts, "__init__.py")).is_file()
            )
            self._seen[parts] = found
        return found


def _detected(folder: tuple[str, ...], inits: _InitCache) -> Package | None:
    """Return the top-level package holding a file in ``folder``, if any.

    Walking up from the file's folder while each folder is a package, the
    last one is the top-level package and its parent is the import root. The
    repo root itself is never a package.
    """
    top = len(folder)
    while top > 0 and inits.is_package(folder[:top]):
        top -= 1
    if top == len(folder):
        return None
    return Package(PurePosixPath(*folder[:top]).as_posix(), folder[top])


def _configured(
    folder: tuple[str, ...], root_parts: tuple[str, ...], inits: _InitCache
) -> Package | None:
    """Return the package a file in ``folder`` belongs to under a configured root."""
    depth = len(root_parts)
    if len(folder) <= depth or folder[:depth] != root_parts:
        return None
    inside = range(depth + 1, len(folder) + 1)
    if not all(inits.is_package(folder[:end]) for end in inside):
        return None
    return Package(PurePosixPath(*root_parts).as_posix(), folder[depth])


def owning_packages(
    root: Path, python: Iterable[str], configured: Sequence[str]
) -> tuple[dict[str, list[Package]], set[str]]:
    """Map each Python file to the packages that could own it.

    Also return the ``python_roots`` entries that matched at least one file.
    """
    inits = _InitCache(root)
    roots = [(r, tuple(PurePosixPath(r).parts)) for r in configured]
    owners: dict[str, list[Package]] = {}
    used_roots: set[str] = set()
    for path in sorted(python):
        folder = PurePosixPath(path).parent.parts
        found = {_detected(folder, inits)}
        for name, parts in roots:
            package = _configured(folder, parts, inits)
            if package is not None:
                used_roots.add(name)
                found.add(package)
        owners[path] = sorted(package for package in found if package is not None)
    return owners, used_roots
