"""Cut a source tree into folders that can each be a module."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.init.path_scope import FOLDER_GLOB_END, is_under

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from agent_practice_sprawl.readers.packages import Package
MIN_MODULE_FILES: Final = 3
HOOKS_FOLDER: Final = "hooks"


@dataclass(frozen=True)
class SourceFolder:
    """A folder that becomes a module, with the names it may take, best first."""

    path: str
    names: tuple[str, ...]


def _package_folder(package: Package) -> str:
    return (PurePosixPath(package.source_root) / package.name).as_posix()


def _size(files: Sequence[str], folder: str) -> int:
    return sum(1 for path in files if is_under(path, folder))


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
        if folder != top and not is_under(folder, top):
            continue
        subs = found.setdefault(folder, (package.name, set()))[1]
        inside = PurePosixPath(path).parent.relative_to(folder).parts
        if inside:
            subs.add(f"{folder}/{inside[0]}")
    return found


def carved_folders(
    top: SourceFolder,
    label: Callable[[str], str],
    files: Sequence[str],
    held: Mapping[str, Package],
) -> tuple[SourceFolder, list[SourceFolder]]:
    """Return the top folder and the folders carved out of it as modules.

    Carved are subpackages, packages (counting the files their carved
    subpackages leave them) and ``hooks`` folders, each only with
    ``MIN_MODULE_FILES`` source files or more. A package that is the top
    folder itself gives the top folder its name.
    """
    carved: dict[str, SourceFolder] = {}
    for folder, (name, subs) in sorted(_packages(top.path, files, held).items()):
        kept = [s for s in sorted(subs) if _size(files, s) >= MIN_MODULE_FILES]
        for sub in kept:
            sub_name = f"{name}.{PurePosixPath(sub).name}"
            carved[sub] = SourceFolder(sub, (sub_name, label(sub)))
        own = _size(files, folder) - sum(_size(files, sub) for sub in kept)
        if folder == top.path:
            top = SourceFolder(top.path, (name, *top.names))
        elif own >= MIN_MODULE_FILES:
            carved[folder] = SourceFolder(folder, (name, label(folder)))
    for path in files:
        parts = PurePosixPath(path).parent.parts
        for depth in range(len(PurePosixPath(top.path).parts) + 1, len(parts) + 1):
            folder = PurePosixPath(*parts[:depth]).as_posix()
            if (
                parts[depth - 1] == HOOKS_FOLDER
                and folder not in carved
                and _size(files, folder) >= MIN_MODULE_FILES
            ):
                carved[folder] = SourceFolder(folder, (label(folder),))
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


def merged(
    parent: SourceFolder, carved: Sequence[SourceFolder], files: Sequence[str]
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
            if is_under(path, folder.path)
            and not any(is_under(path, deeper) for deeper in slots)
        )
        children = [
            key
            for key in slots
            if is_under(key, folder.path)
            and not any(
                is_under(key, mid) and is_under(mid, folder.path) for mid in slots
            )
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
