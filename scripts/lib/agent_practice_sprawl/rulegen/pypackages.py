"""Python package names of the repo's files, as import-linter needs them.

Each file's dotted name counts from the highest folder that still holds an
``__init__.py``, and a package whose ``__init__.py`` the module owns stands
for everything under it, unless another module owns a file there.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

INIT: Final = "__init__.py"


def dotted(path: str, inits: set[str]) -> tuple[str, str] | None:
    """``(import root folder, dotted name)`` of a ``.py`` file, else None."""
    file = PurePosixPath(path)
    if file.suffix != ".py":
        return None
    parts = [] if file.name == INIT else [file.stem]
    folder = file.parent
    while (folder / INIT).as_posix() in inits and folder.name:
        parts.insert(0, folder.name)
        folder = folder.parent
    named = parts and all(part.isidentifier() for part in parts)
    return (folder.as_posix(), ".".join(parts)) if named else None


def _above(name: str) -> list[str]:
    """Every package that holds ``name``."""
    parts = name.split(".")
    return [".".join(parts[:end]) for end in range(1, len(parts))]


@dataclass(frozen=True)
class Packages:
    """Each module's top dotted names, and the packages more than one module fills.

    A package in ``split`` stands for its ``__init__.py`` alone: another module
    owns a file below it, so its own module's files below it are listed too.
    """

    names: dict[str, list[str]]
    split: frozenset[str]
    parents: frozenset[str]

    def owner(self, name: str) -> str | None:
        """The module of a dotted name, from its nearest listed package."""
        listed = {n: module for module, names in self.names.items() for n in names}
        near = [n for n in (name, *reversed(_above(name))) if n in listed]
        return listed[near[0]] if near else None

    def exact(self, names: Sequence[str]) -> list[str]:
        """``names`` as import-linter needs them when it reads each as one module."""
        return sorted({*names, *map(self.inside, names)})

    def inside(self, name: str) -> str:
        """Import-linter's pattern for the files of ``name``: a file is only itself."""
        whole = name in self.parents and name not in self.split
        return f"{name}.**" if whole else name


def _owners(files: Sequence[str], owner: Callable[[str], str]) -> dict[str, str]:
    """The module of each dotted name that is a package or inside one."""
    inits = {p for p in files if PurePosixPath(p).name == INIT}
    named = [(path, dotted(path, inits)) for path in files]
    return {
        found[1]: owner(path)
        for path, found in named
        if found is not None and ("." in found[1] or path.endswith(INIT))
    }


def packages(files: Sequence[str], owner: Callable[[str], str]) -> Packages:
    """Each module's top dotted names in packages, which import-linter needs."""
    owners = _owners(files, owner)
    above = {name: _above(name) for name in owners}
    split = {
        package
        for name, module in owners.items()
        for package in above[name]
        if owners.get(package, module) != module
    }
    names: dict[str, list[str]] = {}
    for name, module in sorted(owners.items()):
        holders = {owners.get(p) for p in above[name] if p not in split}
        if module not in holders:
            names.setdefault(module, []).append(name)
    parents = {package for packages in above.values() for package in packages}
    return Packages(names, frozenset(split), frozenset(parents))


def import_roots(files: Sequence[str]) -> list[str]:
    """The folders Python must have on its path to import every package."""
    inits = {p for p in files if PurePosixPath(p).name == INIT}
    roots = {found[0] for p in files if (found := dotted(p, inits)) is not None}
    return sorted(roots)
