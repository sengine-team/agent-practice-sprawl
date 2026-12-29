"""What part of a repo ``init`` measures, and which modules it proposes there.

``init --paths`` limits init to folder globs such as ``plugins/x/**``. Each
folder a glob matches is a scope root; without ``--paths`` the repo itself is
the only root. Inside a root, each first-level folder is a module. Python
packages, their subpackages and ``hooks/`` folders found inside it become
modules of their own when they hold at least ``MIN_MODULE_FILES`` source files.
Each module takes ``<folder>/**`` and comes before any module whose folder
holds it, so ``lines.module_of`` (first match) gives a file to the deepest
one, and a folder added later falls into the module around it.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from functools import partial
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.init.folders import SourceFolder, carved_folders, merged
from agent_practice_sprawl.lines import TESTS_MODULE, UNASSIGNED

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from agent_practice_sprawl.init.path_scope import PathScope
    from agent_practice_sprawl.readers.packages import Package
RESERVED_NAMES: Final = frozenset({TESTS_MODULE, UNASSIGNED})


@dataclass(frozen=True)
class ProposedModule:
    """One module init proposes: its name, its path globs and its files."""

    name: str
    paths: tuple[str, ...]
    files: tuple[str, ...]


@dataclass(frozen=True)
class ProposedTests:
    """One test module init proposes: its name, its ``tests`` globs and files."""

    name: str
    globs: tuple[str, ...]
    files: tuple[str, ...]


@dataclass(frozen=True)
class Layout:
    """What init writes: source and test globs, modules, and unassigned files."""

    source: tuple[str, ...]
    tests: tuple[str, ...]
    modules: tuple[ProposedModule, ...]
    unassigned: tuple[str, ...]
    generated: tuple[str, ...] = ()
    vendor: tuple[str, ...] = ()
    test_modules: tuple[ProposedTests, ...] = ()


def _named(lead: str, root: str, folder: str) -> str:
    """Name a folder by its path inside the root, led by the root's ``lead``."""
    inside = PurePosixPath(folder).relative_to(root or ".").parts
    return "-".join((lead, *inside) if lead else inside)


def _unique(names: Sequence[str], taken: set[str]) -> str:
    """Return the first free name; else the last one with ``-dir``, numbered."""
    for name in names:
        if name not in taken and name not in RESERVED_NAMES:
            taken.add(name)
            return name
    base = f"{names[-1]}-dir"
    name, count = base, 1
    while name in taken or name in RESERVED_NAMES:
        count += 1
        name = f"{base}-{count}"
    taken.add(name)
    return name


def _top(path: str, root: str) -> str | None:
    """Return the first-level folder of ``path`` in ``root``; None at the root."""
    inside = PurePosixPath(path).relative_to(root or ".").parts
    if len(inside) < 2 or inside[0].startswith("."):
        return None
    return (PurePosixPath(root) / inside[0]).as_posix() if root else inside[0]


def _leads(roots: Iterable[str]) -> dict[str, str]:
    """Lead each root's module names with its folder name, or its whole path
    when two roots share a folder name. The repo root leads with nothing."""
    names = Counter(PurePosixPath(root).name for root in roots if root)
    return {
        root: ""
        if not root
        else PurePosixPath(root).name
        if names[PurePosixPath(root).name] == 1
        else root.replace("/", "-")
        for root in roots
    }


def propose(
    paths: Sequence[str],
    scope: PathScope,
    held: Mapping[str, Package],
    test_globs: Sequence[str],
) -> Layout:
    """Return the layout init writes for the source ``paths`` (already filtered).

    ``held`` maps each Python file to the package that holds it, from
    ``graph.python_packages``.
    """
    unassigned: list[str] = []
    groups: dict[tuple[str, str], list[str]] = {}
    for path in paths:
        root = scope.root_of(path)
        top = _top(path, root)
        if top is None:
            unassigned.append(path)
        else:
            groups.setdefault((root, top), []).append(path)
    leads = _leads({root for root, _ in groups})
    taken: set[str] = set()
    modules: list[ProposedModule] = []
    for (root, top), files in sorted(groups.items()):
        label = partial(_named, leads[root], root)
        start = SourceFolder(top, (label(top), top.replace("/", "-")))
        parent, carved = carved_folders(start, label, files, held)
        for slot in merged(parent, carved, files):
            name = _unique(slot.names, taken)
            modules.append(ProposedModule(name, slot.paths, slot.files))
    return Layout(
        source=tuple(scope.source_globs(paths)),
        tests=tuple(test_globs),
        modules=tuple(modules),
        unassigned=tuple(unassigned),
    )
