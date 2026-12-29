"""Which names in a Python file come from a third-party dependency.

Read from the ``import-python`` and ``internals-alias`` ast-grep matches.
Third-party means not one of the repo's own packages (``own_packages``) and not
in ``sys.stdlib_module_names``.
"""

from __future__ import annotations

import sys
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.readers.grimp_graph import graph_python_files
from agent_practice_sprawl.readers.package_coverage import python_packages

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.matches import Match

ALIAS_RULE: Final = "internals-alias"
IMPORT_PYTHON: Final = "import-python"


def _own_names(path: str, source_root: str) -> str | None:
    """The top-level name ``path`` gives under ``source_root``, else ``None``.

    A ``.py`` file directly there gives its stem; a deeper one, its first folder.
    """
    prefix = "" if source_root == "." else f"{source_root}/"
    if not path.startswith(prefix):
        return None
    parts = PurePosixPath(path.removeprefix(prefix)).parts
    if len(parts) == 1:
        return PurePosixPath(parts[0]).stem
    return parts[0]


def own_packages(root: Path, cfg: Config, files: Sequence[str]) -> frozenset[str]:
    """The names the repo itself provides as top-level imports.

    That is every package the graph finds, plus, under each import root (the
    repo root, ``[graph] python_roots`` and each package's source root), every
    ``.py`` file's stem and every folder holding ``.py`` files, so sibling
    single-file modules and namespace packages are not taken for dependencies.
    """
    python = graph_python_files(files, cfg)
    found = python_packages(root, python, cfg.python_roots)
    roots = {".", *cfg.python_roots, *(p.source_root for p in found.packages)}
    names = {package.name for package in found.packages}
    for source_root in roots:
        names.update(n for n in (_own_names(path, source_root) for path in python) if n)
    return frozenset(names)


def _is_third_party(top: str, own: Collection[str]) -> bool:
    return bool(top) and top not in own and top not in sys.stdlib_module_names


def _import_names(found: Match) -> tuple[str, list[tuple[str, str]]] | None:
    """The top-level module and the ``(local name, imported name)`` pairs.

    A bare ``import a.b`` gives ``("a", [("a", "a.b")])``. A relative import
    gives ``None``.
    """
    module = found.captures.get("M", "")
    if not module or module.startswith("."):
        return None
    top = module.split(".", 1)[0]
    if "NAMES" not in found.captures:
        return top, [(top, module)]
    pairs: list[tuple[str, str]] = []
    for item in found.captures["NAMES"].split(","):
        name, _, alias = item.partition(" as ")
        name, alias = name.strip(), alias.strip()
        if name and name != "*":
            pairs.append((alias or name, name))
    return top, pairs


def third_party_imports(
    matches: Sequence[Match], own: Collection[str]
) -> dict[str, dict[str, set[str]]]:
    """Per file: each third-party top-level module to the names imported from it."""
    used: dict[str, dict[str, set[str]]] = {}
    for found in matches:
        if found.rule != IMPORT_PYTHON:
            continue
        parsed = _import_names(found)
        if parsed is None or not _is_third_party(parsed[0], own):
            continue
        top, pairs = parsed
        names = used.setdefault(found.path, {}).setdefault(top, set())
        names.update(imported for _, imported in pairs)
    return used


def third_party_locals(
    matches: Sequence[Match], own: Collection[str]
) -> dict[str, dict[str, str]]:
    """Per file: each local name an import binds to its third-party module."""
    bound: dict[str, dict[str, str]] = {}
    for found in matches:
        if found.rule == ALIAS_RULE:
            top = found.captures.get("X", "").split(".", 1)[0]
            pairs = [(found.captures.get("Y", ""), top)]
            parsed = (top, pairs)
        else:
            parsed = _import_names(found) if found.rule == IMPORT_PYTHON else None
        if parsed is None or not _is_third_party(parsed[0], own):
            continue
        file_names = bound.setdefault(found.path, {})
        for local, _ in parsed[1]:
            if local:
                file_names[local] = parsed[0]
    return bound
