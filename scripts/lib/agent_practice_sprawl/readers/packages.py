"""Which Python package owns each file, and the oldest Python each must run on."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.jsonshape import is_list, is_object

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

type Version = tuple[int, int]
_MINIMUM: Final = re.compile(r"^\s*(?:>=|~=|==)\s*(3\.\d+)")
_CHECKERS: Final = ("basedpyright", "pyright")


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


def _pyproject(root: Path) -> dict[str, object]:
    try:
        return tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}


def _at(data: object, *keys: str) -> object:
    """The value at a path of nested tables, or ``None``."""
    for key in keys:
        data = data.get(key) if is_object(data) else None
    return data


def _requires(data: dict[str, object]) -> str | None:
    spec = _at(data, "project", "requires-python")
    clauses = spec.split(",") if isinstance(spec, str) else []
    return next((m[1] for m in map(_MINIMUM.match, clauses) if m), None)


def requires_python(root: Path) -> str | None:
    """Return the ``X.Y`` minimum of ``[project] requires-python``, or ``None``.

    The minimum is the first ``>=``, ``~=`` or ``==`` clause, such as ``3.14``
    from ``>=3.14``. A missing or unreadable ``pyproject.toml``, no such key,
    or no such clause gives ``None``.
    """
    return _requires(_pyproject(root))


def _version(text: object) -> Version | None:
    found = re.fullmatch(r"(\d+)\.(\d+)", text) if isinstance(text, str) else None
    return (int(found[1]), int(found[2])) if found else None


def _environments(data: dict[str, object]) -> list[tuple[PurePosixPath, Version]]:
    """The folders a type checker is told to read as another Python, in order."""
    found: list[tuple[PurePosixPath, Version]] = []
    for checker in _CHECKERS:
        listed = _at(data, "tool", checker, "executionEnvironments")
        for item in listed if is_list(listed) else []:
            folder, version = _at(item, "root"), _version(_at(item, "pythonVersion"))
            if isinstance(folder, str) and version is not None:
                found.append((PurePosixPath(folder), version))
    return found


class PythonTargets:
    """The oldest Python each file of one repo must run on."""

    def __init__(self, root: Path) -> None:
        data = _pyproject(root)
        self._minimum: Version | None = _version(_requires(data))
        self._environments: list[tuple[PurePosixPath, Version]] = _environments(data)

    def oldest(self, path: str) -> Version | None:
        """The type checker's version for the folder of ``path``, else the project's."""
        for folder, version in self._environments:
            if PurePosixPath(path).is_relative_to(folder):
                return version
        return self._minimum
