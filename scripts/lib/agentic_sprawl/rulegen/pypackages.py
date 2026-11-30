"""Python package names of the repo's files, as import-linter needs them.

Each file's dotted name counts from the highest folder that still holds an
``__init__.py``, and a package whose ``__init__.py`` the module owns stands
for everything under it.
"""

from __future__ import annotations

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


def packages(files: Sequence[str], owner: Callable[[str], str]) -> dict[str, list[str]]:
    """Each module's top dotted names in packages, which import-linter needs."""
    inits = {p for p in files if PurePosixPath(p).name == INIT}
    names: dict[str, set[str]] = {}
    for path in files:
        found = dotted(path, inits)
        if found is not None and ("." in found[1] or path.endswith(INIT)):
            names.setdefault(owner(path), set()).add(found[1])
    return {
        module: sorted(
            n for n in found if not any(n.startswith(f"{q}.") for q in found)
        )
        for module, found in names.items()
    }


def import_roots(files: Sequence[str]) -> list[str]:
    """The folders Python must have on its path to import every package."""
    inits = {p for p in files if PurePosixPath(p).name == INIT}
    roots = {found[0] for p in files if (found := dotted(p, inits)) is not None}
    return sorted(roots)
