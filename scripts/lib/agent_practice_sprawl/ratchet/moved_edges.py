"""Trace a cross-module import edge through file moves (owner decision 50).

A file the config alone moves into a module that is new since the
baseline's commit, such as a split, counts as moved too. As for consumers
(``moved_consumers``), an edge is traced only when each end kept its module
or is now in a module new since then: a file that joins a module that
already existed brings a new import to it. An edge is traced to its id
before a move only when the importer's old file imported the old path at
the baseline's commit, so a new import in a moved file is still new.
"""

from __future__ import annotations

import ast
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.readers.gitcalls import run_git
from agent_practice_sprawl.readers.graph import (
    EDGE_ARROW,
    EDGE_IMPORTERS,
    EDGE_SEP,
    edge_id,
    imported_names,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.ratchet.moves import Moves
    from agent_practice_sprawl.readers.gitcalls import Deadline


def _blobs(
    root: Path, commit: str, paths: Iterable[str], deadline: Deadline
) -> dict[str, bytes]:
    """The contents of ``paths`` at ``commit``, read in one git call; missing ones left out."""
    wanted = sorted(set(paths))
    given = b"".join(f"{commit}:./{path}\0".encode() for path in wanted)
    out = run_git(root, "cat-file", "--batch", "-z", deadline=deadline, given=given)
    if out is None:
        return {}
    found: dict[str, bytes] = {}
    at = 0
    for path in wanted:
        end = out.find(b"\n", at)
        if end < 0:
            break
        header = out[at:end].split()
        at = end + 1
        if len(header) != 3 or not header[2].isdigit():
            continue  # "<name> missing": no content follows
        size = int(header[2])
        if header[1] == b"blob":
            found[path] = out[at : at + size]
        at += size + 1
    return found


def _dotted(path: str, tree: Collection[str]) -> str | None:
    """A ``.py`` file's module name, from the ``__init__.py`` files in ``tree``."""
    parts = PurePosixPath(path).with_suffix("").parts
    folder = parts[:-1]
    top = len(folder)
    while top > 0 and PurePosixPath(*folder[:top], "__init__.py").as_posix() in tree:
        top -= 1
    if top == len(folder):
        return None
    names = list(parts[top:])
    return ".".join(names[:-1] if names[-1] == "__init__" else names)


def imports_at(
    root: Path, commit: str, files: Iterable[str], deadline: Deadline
) -> dict[str, frozenset[str]]:
    """Map each Python file in ``files`` to the files it imported at ``commit``.

    Imports are read with ``graph.imported_names`` and resolved against the
    packages in ``commit``'s tree. A file missing then, or that does not
    parse, is left out.
    """
    listing = run_git(
        root, "ls-tree", "-r", "--name-only", "-z", commit, deadline=deadline
    )
    if listing is None:
        return {}
    tree = {
        path for path in listing.decode("utf-8", errors="replace").split("\0") if path
    }
    by_name = {
        name: path
        for path in tree
        if path.endswith(".py") and (name := _dotted(path, tree)) is not None
    }
    result: dict[str, frozenset[str]] = {}
    for path, text in _blobs(root, commit, files, deadline).items():
        try:
            parsed = ast.parse(text)
        except (SyntaxError, ValueError):
            continue
        module = _dotted(path, tree) or ""
        package = module if path.endswith("__init__.py") else module.rpartition(".")[0]
        names = imported_names(parsed, package)
        result[path] = frozenset(by_name[name] for name in names if name in by_name)
    return result


def _changed(moves: Moves, path: str, now: str) -> bool:
    """True when the file moved, or the config moved it into a module that is
    new since the baseline's commit (owner decision 50)."""
    if moves.old_path(path) != path:
        return True
    return moves.old_module(path) != now and moves.is_new_module(now)


def _kept(moves: Moves, path: str, now: str) -> bool:
    """True when the file's module ``now`` is its old one or new since the
    baseline's commit, the rule ``moved_consumers`` uses for importers."""
    return moves.old_module(path) == now or moves.is_new_module(now)


def _moved_pairs(
    moves: Moves, importers: Mapping[str, Sequence[str]]
) -> list[tuple[str, str, str]]:
    """``(edge id, importer, imported path)`` for each edge end that changed,
    when neither end joined a module that existed at the baseline's commit."""
    pairs: list[tuple[str, str, str]] = []
    for ident, files in importers.items():
        modules, _sep, path = ident.rpartition(EDGE_SEP)
        source, _arrow, target = modules.partition(EDGE_ARROW)
        if not _kept(moves, path, target):
            continue
        moved = _changed(moves, path, target)
        pairs += [
            (ident, importer, path)
            for importer in files
            if (moved or _changed(moves, importer, source))
            and _kept(moves, importer, source)
        ]
    return pairs


def edge_origins(
    moves: Moves,
    importers: Mapping[str, Sequence[str]],
    imported: Mapping[str, Collection[str]],
) -> dict[str, set[str]]:
    """Map each old edge id to the measured edge ids it became through moves.

    ``importers`` maps each measured edge id to the files that import its
    path. ``imported`` maps an old file to the old paths it imported at the
    baseline's commit. An edge with an end that moved, or that the config
    put in a new module, is traced only when no end joined a module that
    existed then and the importer's old file imported the old path then: its
    old id names the old path and the modules the old paths were in under
    the old config.
    """
    origins: dict[str, set[str]] = {}
    for ident, importer, path in _moved_pairs(moves, importers):
        old_path, old_importer = moves.old_path(path), moves.old_path(importer)
        if old_path not in imported.get(old_importer, ()):
            continue
        source, target = moves.old_module(importer), moves.old_module(path)
        if source != target:
            origins.setdefault(edge_id(source, target, old_path), set()).add(ident)
    return origins


def moved_importers(moves: Moves, importers: Mapping[str, Sequence[str]]) -> set[str]:
    """The old paths of the importers of each edge with an end that moved."""
    return {
        moves.old_path(importer) for _i, importer, _p in _moved_pairs(moves, importers)
    }


def edge_importers(extra: Mapping[str, object]) -> dict[str, list[str]]:
    """Read ``extra[graph.EDGE_IMPORTERS]``: each edge id with its importers."""
    raw = extra.get(EDGE_IMPORTERS)
    if not is_object(raw):
        return {}
    return {
        ident: [path for path in files if isinstance(path, str)]
        for ident, files in raw.items()
        if is_list(files)
    }
