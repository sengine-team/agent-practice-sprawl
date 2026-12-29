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

from agent_practice_sprawl.files import SOURCE_SUFFIXES, matches
from agent_practice_sprawl.lines import TESTS_MODULE, UNASSIGNED

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.readers.graph import Package

ALL: Final = "**"
FOLDER_GLOB_END: Final = "/**"
MIN_MODULE_FILES: Final = 3
HOOKS_FOLDER: Final = "hooks"
RESERVED_NAMES: Final = frozenset({TESTS_MODULE, UNASSIGNED})
GLOB_CHARS: Final = frozenset("*?[")


class PathsError(ValueError):
    """A ``--paths`` glob init cannot scope to."""


@dataclass(frozen=True)
class PathScope:
    """The folder globs init measures, each without its trailing ``/**``.

    An empty ``prefixes`` means the whole repo.
    """

    prefixes: tuple[str, ...] = ()

    def globs(self) -> tuple[str, ...]:
        """Return the folder globs, or ``("**",)`` for the whole repo."""
        if not self.prefixes:
            return (ALL,)
        return tuple(f"{prefix}{FOLDER_GLOB_END}" for prefix in self.prefixes)

    def contains(self, path: str) -> bool:
        """True when ``path`` is inside one of the folders."""
        return not self.prefixes or matches(path, self.globs())

    def root_of(self, path: str) -> str:
        """Return the scope root folder holding ``path``; ``""`` is the repo.

        A prefix has no ``**``, so its depth is fixed and the root is the
        path cut to that depth. The deepest matching prefix wins.
        """
        parts = PurePosixPath(path).parts
        best = ""
        for prefix in self.prefixes:
            depth = len(PurePosixPath(prefix).parts)
            if len(parts) > depth and PurePosixPath(*parts[:depth]).full_match(prefix):
                candidate = PurePosixPath(*parts[:depth]).as_posix()
                if len(candidate) > len(best):
                    best = candidate
        return best

    def source_globs(self, paths: Sequence[str]) -> list[str]:
        """Return source globs for the whole repo or suffixes found in scoped folders."""
        if not self.prefixes:
            return [f"**/*{suffix}" for suffix in sorted(SOURCE_SUFFIXES)]
        found: set[str] = set()
        for path in paths:
            suffix = PurePosixPath(path).suffix
            found.update(
                f"{prefix}/**/*{suffix}"
                for prefix in self.prefixes
                if matches(path, (f"{prefix}{FOLDER_GLOB_END}",))
            )
        return sorted(found)

    def test_globs(self, base: Sequence[str]) -> tuple[str, ...]:
        """Return the ``base`` test globs put under each folder.

        ``**/tests/**`` becomes ``<folder>/**/tests/**`` and the root-anchored
        ``tests/**`` becomes ``<folder>/tests/**``.
        """
        if not self.prefixes:
            return tuple(base)
        return tuple(f"{prefix}/{glob}" for prefix in self.prefixes for glob in base)


def _has_glob(text: str) -> bool:
    return any(char in GLOB_CHARS for char in text)


def _folder_text(root: Path, given: str, text: str) -> str:
    """Return ``text`` as a folder glob without ``/**``, or raise PathsError.

    A glob ending in ``/**`` is taken as is. A plain path must be a folder. A
    glob without ``/**``, such as ``plugins/*``, must match only folders.
    """
    if text.endswith(FOLDER_GLOB_END):
        return text.removesuffix(FOLDER_GLOB_END)
    if not _has_glob(text):
        target = root / text
        if not target.exists():
            raise PathsError(f"--paths {given!r} does not exist")
        if target.is_dir():
            return text
    elif ALL not in PurePosixPath(text).parts:
        found = list(root.glob(text))
        if found and all(match.is_dir() for match in found):
            return text
    raise PathsError(
        f"--paths {given!r} must be a folder, a glob that matches only folders, "
        "or a folder glob ending in /**, such as 'src/**'"
    )


def _prefix(root: Path, given: str) -> str:
    """Return the folder prefix of one ``--paths`` glob, or raise PathsError."""
    text = given.strip().removeprefix("./").rstrip("/")
    if text in {ALL, ""}:
        return ""
    path = PurePosixPath(text)
    if path.is_absolute() or ".." in path.parts:
        raise PathsError(
            f"--paths {given!r} must be a folder inside the repo, relative to its root"
        )
    path = PurePosixPath(_folder_text(root, given, text))
    if ALL in path.parts:
        raise PathsError(f"--paths {given!r} must have no ** before the final /**")
    return path.as_posix()


def parse_paths(root: Path, given: Sequence[str]) -> PathScope:
    """Return the scope of the ``--paths`` globs; no globs is the whole repo."""
    prefixes = [_prefix(root, glob) for glob in given]
    if "" in prefixes:
        return PathScope()
    return PathScope(tuple(dict.fromkeys(prefixes)))


def _roots_by_prefix(scope: PathScope, files: Iterable[str]) -> dict[str, set[str]]:
    """Map each prefix to the folders it matches that hold one of ``files``."""
    found: dict[str, set[str]] = {prefix: set() for prefix in scope.prefixes}
    for path in files:
        parts = PurePosixPath(path).parts
        for prefix in scope.prefixes:
            depth = len(PurePosixPath(prefix).parts)
            folder = PurePosixPath(*parts[:depth])
            if len(parts) > depth and folder.full_match(prefix):
                found[prefix].add(folder.as_posix())
    return found


def resolve_roots(scope: PathScope, files: Iterable[str]) -> PathScope:
    """Drop prefixes whose folders another prefix already covers.

    ``plugins/a`` is dropped next to ``plugins/*``; of two prefixes with the
    same folders, the first given stays. Raises PathsError when a folder of
    one prefix holds a folder of another, such as ``plugins`` and
    ``plugins/a``, naming both.
    """
    roots = _roots_by_prefix(scope, files)
    kept: list[str] = []
    for index, prefix in enumerate(scope.prefixes):
        mine = roots[prefix]
        covered = any(
            other != prefix
            and mine <= roots[other]
            and (mine != roots[other] or scope.prefixes.index(other) < index)
            for other in scope.prefixes
        )
        if not covered:
            kept.append(prefix)
    for outer_prefix in kept:
        for inner_prefix in kept:
            for outer in roots[outer_prefix]:
                for inner in roots[inner_prefix]:
                    if _under(inner, outer):
                        raise PathsError(
                            f"--paths {outer_prefix}/** and {inner_prefix}/** "
                            f"overlap: folder {outer} holds {inner}; give only one"
                        )
    return PathScope(tuple(kept))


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


@dataclass(frozen=True)
class _Folder:
    """A folder that becomes a module, with the names it may take, best first."""

    path: str
    names: tuple[str, ...]


def _under(path: str, folder: str) -> bool:
    return path.startswith(f"{folder}/")


def _named(lead: str, root: str, folder: str) -> str:
    """Name a folder by its path inside the root, led by the root's ``lead``."""
    inside = PurePosixPath(folder).relative_to(root or ".").parts
    return "-".join((lead, *inside) if lead else inside)


def _package_folder(package: Package) -> str:
    return (PurePosixPath(package.source_root) / package.name).as_posix()


def _size(files: Sequence[str], folder: str) -> int:
    return sum(1 for path in files if _under(path, folder))


def _packages(
    top: str, files: Sequence[str], held: Mapping[str, Package]
) -> dict[str, tuple[str, set[str]]]:
    """Map each package folder in ``top`` to its name and its subpackage folders."""
    found: dict[str, tuple[str, set[str]]] = {}
    for path in files:
        package = held.get(path)
        if package is None:
            continue
        folder = _package_folder(package)
        if folder != top and not _under(folder, top):
            continue
        subs = found.setdefault(folder, (package.name, set()))[1]
        inside = PurePosixPath(path).parent.relative_to(folder).parts
        if inside:
            subs.add(f"{folder}/{inside[0]}")
    return found


def _carved(
    top: _Folder,
    label: Callable[[str], str],
    files: Sequence[str],
    held: Mapping[str, Package],
) -> tuple[_Folder, list[_Folder]]:
    """Return the top folder and the folders carved out of it as modules.

    Carved are subpackages, packages (counting the files their carved
    subpackages leave them) and ``hooks`` folders, each only with
    ``MIN_MODULE_FILES`` source files or more. A package that is the top
    folder itself gives the top folder its name.
    """
    carved: dict[str, _Folder] = {}
    for folder, (name, subs) in sorted(_packages(top.path, files, held).items()):
        kept = [s for s in sorted(subs) if _size(files, s) >= MIN_MODULE_FILES]
        for sub in kept:
            sub_name = f"{name}.{PurePosixPath(sub).name}"
            carved[sub] = _Folder(sub, (sub_name, label(sub)))
        own = _size(files, folder) - sum(_size(files, sub) for sub in kept)
        if folder == top.path:
            top = _Folder(top.path, (name, *top.names))
        elif own >= MIN_MODULE_FILES:
            carved[folder] = _Folder(folder, (name, label(folder)))
    for path in files:
        parts = PurePosixPath(path).parent.parts
        for depth in range(len(PurePosixPath(top.path).parts) + 1, len(parts) + 1):
            folder = PurePosixPath(*parts[:depth]).as_posix()
            if (
                parts[depth - 1] == HOOKS_FOLDER
                and folder not in carved
                and _size(files, folder) >= MIN_MODULE_FILES
            ):
                carved[folder] = _Folder(folder, (label(folder),))
    return top, [carved[f] for f in sorted(carved)]


@dataclass(frozen=True)
class _Slot:
    """A module being built: the folder it sits at, names, paths and files."""

    folder: str
    names: tuple[str, ...]
    paths: tuple[str, ...]
    files: tuple[str, ...]


def _depth(folder: str) -> int:
    return len(PurePosixPath(folder).parts)


def _merged(
    parent: _Folder, carved: Sequence[_Folder], files: Sequence[str]
) -> list[_Slot]:
    """Return the modules of one top folder, each before any folder holding it.

    Each folder takes ``<folder>/**`` and the files no deeper module takes,
    which is what ``lines.module_of`` gives in this order. A folder whose own
    files number under ``MIN_MODULE_FILES`` merges into its largest module
    child; that module moves to the folder's place and also takes
    ``<folder>/**``, so a folder added there later still has a module.
    """
    folders = sorted([*carved, parent], key=lambda f: (-_depth(f.path), f.path))
    slots: dict[str, _Slot] = {}
    for folder in folders:
        own = tuple(
            path
            for path in files
            if _under(path, folder.path)
            and not any(_under(path, deeper) for deeper in slots)
        )
        children = [
            key
            for key in slots
            if _under(key, folder.path)
            and not any(_under(key, mid) and _under(mid, folder.path) for mid in slots)
        ]
        glob = f"{folder.path}{FOLDER_GLOB_END}"
        if len(own) < MIN_MODULE_FILES and children:
            key = min(children, key=lambda c: (-len(slots[c].files), c))
            child = slots.pop(key)
            slots[folder.path] = _Slot(
                folder.path, child.names, (*child.paths, glob), (*child.files, *own)
            )
        elif own:
            slots[folder.path] = _Slot(folder.path, folder.names, (glob,), own)
    ordered = sorted(slots.values(), key=lambda s: (-_depth(s.folder), s.folder))
    return [_Slot(s.folder, s.names, s.paths, tuple(sorted(s.files))) for s in ordered]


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
        start = _Folder(top, (label(top), top.replace("/", "-")))
        parent, carved = _carved(start, label, files, held)
        for slot in _merged(parent, carved, files):
            name = _unique(slot.names, taken)
            modules.append(ProposedModule(name, slot.paths, slot.files))
    return Layout(
        source=tuple(scope.source_globs(paths)),
        tests=tuple(test_globs),
        modules=tuple(modules),
        unassigned=tuple(unassigned),
    )
