"""Which repo module a Python import names."""

from __future__ import annotations

import posixpath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable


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
    folder = posixpath.dirname(importer)
    name = module.lstrip(".")
    dots = len(module) - len(name)
    if dots:
        depth = len([p for p in folder.split("/") if p])
        if dots - 1 > depth:
            return False
        for _ in range(dots - 1):
            folder = posixpath.dirname(folder)
        bases = [folder]
    else:
        bases = [folder, *roots, "src", ""]
    parts = [p for p in name.split(".") if p]
    for base in dict.fromkeys(bases):
        if not parts:
            if dots and _python_package(base, files, namespace=namespace):
                return True
            continue
        stem = posixpath.join(base, *parts)
        if f"{stem}.py" in files or _python_package(stem, files, namespace=namespace):
            return True
    return False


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
