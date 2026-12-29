"""Which repo module a Python import names."""

from __future__ import annotations

import posixpath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable


def _import_bases(importer: str, dots: int, roots: Iterable[str]) -> list[str]:
    """The folders an import can start from; none when it leaves the repository."""
    folder = posixpath.dirname(importer)
    if not dots:
        return [folder, *roots, "src", ""]
    if dots - 1 > len([p for p in folder.split("/") if p]):
        return []
    for _ in range(dots - 1):
        folder = posixpath.dirname(folder)
    return [folder]


def python_repo_module(
    module: str,
    importer: str,
    files: Collection[str],
    roots: Iterable[str] = (),
    *,
    namespace: bool = True,
) -> bool:
    """Resolve the full module, confining relative imports to the repository.

    Attribute owners must be files or regular packages. Namespace packages
    are valid only when resolving imports.
    """
    name = module.lstrip(".")
    dots = len(module) - len(name)
    bases = dict.fromkeys(_import_bases(importer, dots, roots))
    parts = [p for p in name.split(".") if p]
    if not parts:
        return dots > 0 and any(
            _python_package(base, files, namespace=namespace) for base in bases
        )
    stems = [posixpath.join(base, *parts) for base in bases]
    return any(
        f"{stem}.py" in files or _python_package(stem, files, namespace=namespace)
        for stem in stems
    )


def _python_package(folder: str, files: Collection[str], *, namespace: bool) -> bool:
    """True when ``folder`` is a package: regular, or namespace if allowed."""
    if posixpath.join(folder, "__init__.py") in files:
        return True
    if not namespace:
        return False
    prefix = f"{folder}/" if folder else ""
    return any(
        f.startswith(prefix) and f.endswith(".py") and "/" not in f[len(prefix) :]
        for f in files
    )
