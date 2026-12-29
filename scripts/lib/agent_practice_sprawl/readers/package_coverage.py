"""The Python packages to scan, and the files the scan leaves out."""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from agent_practice_sprawl.readers.packages import Package, owning_packages

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence


@dataclass(frozen=True)
class PythonPackages:
    """The packages grimp reads and the ``.py`` files they were found from.

    ``files`` are the Python files looked at. ``held`` maps each file a
    package holds to that package. ``notes`` are info notes about packages
    left out; their files are not held.
    """

    packages: tuple[Package, ...]
    files: frozenset[str]
    held: dict[str, Package]
    notes: tuple[str, ...]

    def unpackaged(self) -> list[str]:
        """Return the sorted files no package holds."""
        return sorted(self.files - set(self.held))


def _skipped_names(
    found: Iterable[Package], roots_by_name: dict[str, set[str]]
) -> tuple[set[str], list[str]]:
    """Return the names to leave out of the graph, and a note for each."""
    names = sorted({package.name for package in found})
    skipped: set[str] = set()
    notes: list[str] = []
    for name in names:
        where = ", ".join(sorted(roots_by_name[name]))
        if name in sys.stdlib_module_names:
            skipped.add(name)
            notes.append(
                f"Python package {name} ({where}) has the name of a standard "
                "library module; its imports are not read"
            )
        elif len(roots_by_name[name]) > 1:
            skipped.add(name)
            notes.append(
                f"Python package {name} is under several import roots "
                f"({where}); its imports are not read"
            )
    return skipped, notes


def _relative_level(path: Path) -> int:
    """Return the deepest relative import level in a Python file, 0 if unreadable."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
        return 0
    return max(
        (node.level for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)),
        default=0,
    )


def _overdeep_names(
    root: Path, owners: Mapping[str, Sequence[Package]], skipped: Collection[str]
) -> tuple[set[str], list[str]]:
    """Return packages with a relative import that climbs above them, and notes.

    grimp 3.20 panics on such an import instead of reporting it, so the
    package is left out. A file ``n`` folders below the import root may use
    at most ``n`` dots.
    """
    levels: dict[str, int] = {}
    bad: dict[str, str] = {}
    for path, found in owners.items():
        for package in found:
            if package.name in skipped or package.name in bad:
                continue
            if path not in levels:
                levels[path] = _relative_level(root / path)
            depth = len(PurePosixPath(path).parent.parts) - len(
                PurePosixPath(package.source_root).parts
            )
            if levels[path] > depth:
                bad[package.name] = path
    notes = [
        f"Python package {name} has a relative import above its top in "
        f"{bad[name]}; its imports are not read"
        for name in sorted(bad)
    ]
    return set(bad), notes


def _held(
    owners: Mapping[str, Sequence[Package]], skipped: Collection[str]
) -> dict[str, Package]:
    """Pick the first kept package for each file that has one."""
    held: dict[str, Package] = {}
    for path, found in owners.items():
        kept = [package for package in found if package.name not in skipped]
        if kept:
            held[path] = kept[0]
    return held


def python_packages(
    root: Path, files: Iterable[str], python_roots: Iterable[str] = ()
) -> PythonPackages:
    """Find the top-level packages that hold the ``.py`` files in ``files``.

    A top-level package is a folder with ``__init__.py`` whose parent has
    none; its parent is the import root. That covers ``src/<pkg>``,
    ``<pkg>`` at the repo root and ``<plugin>/scripts/<pkg>`` alike. Each
    folder in ``python_roots`` adds its child packages as top-level packages
    too, even when the root folder has an ``__init__.py`` of its own. A file
    counts as held only when every folder from its package down to it has an
    ``__init__.py``, since grimp skips other folders. A package counts only
    when it holds one of ``files``, so test packages appear only when test
    files are passed.

    Some packages are left out with a note: a name under more than one
    import root, since one interpreter imports only one of them, and a name
    the standard library uses, since the interpreter imports that module
    instead, and a package with a relative import that climbs above it,
    since grimp panics on one. A ``python_roots`` entry that holds no package gets a note too.
    """
    configured = list(dict.fromkeys(python_roots))
    python = frozenset(path for path in files if path.endswith(".py"))
    owners, used_roots = owning_packages(root, python, configured)
    every = {package for found in owners.values() for package in found}
    roots_by_name: dict[str, set[str]] = {}
    for package in every:
        roots_by_name.setdefault(package.name, set()).add(package.source_root)
    skipped, notes = _skipped_names(every, roots_by_name)
    overdeep, overdeep_notes = _overdeep_names(root, owners, skipped)
    skipped |= overdeep
    notes += overdeep_notes
    notes += [
        f"[graph] python_roots entry {name} holds no Python package"
        for name in configured
        if name not in used_roots
    ]
    held = _held(owners, skipped)
    packages = tuple(sorted(p for p in every if p.name not in skipped))
    return PythonPackages(packages, python, held, tuple(notes))
