"""Whether a Rust ``fs::`` call surely reaches the repo's own ``fs`` module."""

from __future__ import annotations

import posixpath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.writes.scopes import encloses

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from agent_practice_sprawl.readers.matches import Match

# Files whose ``mod`` files sit beside them, not in a folder of their name.
_MOD_ROOTS: Final = frozenset({"lib", "main", "mod"})
# Folders whose files are crate roots, so where their ``mod`` files live varies.
_ROOT_FOLDERS: Final = frozenset({"bin", "examples", "tests", "benches"})


def _encloses(outer: Match, inner: Match) -> bool:
    around, span = outer.byte_range, inner.byte_range
    return around is not None and span is not None and encloses(around, span)


def _visible(mod: Match, call: Match, here: Sequence[Match]) -> bool:
    """True when ``call`` is in the module that declares ``mod``, and in its scope."""
    scopes = [m for m in here if m.rule == "write-scope-rust"]
    for scope in scopes:
        if _encloses(scope, mod) and not _encloses(scope, call):
            return False
    return not any(
        "MOD" in s.captures and _encloses(s, call) and not _encloses(s, mod)
        for s in scopes
    )


def _module_file(path: str, files: Collection[str]) -> str | None:
    """The one file ``mod fs;`` in ``path`` loads, when the layout leaves no doubt."""
    folder, _, name = path.rpartition("/")
    stem = name.removesuffix(".rs")
    if stem not in _MOD_ROOTS:
        if stem == "build" or posixpath.basename(folder) in _ROOT_FOLDERS:
            return None
        folder = posixpath.join(folder, stem)
    found = [
        candidate
        for leaf in ("fs.rs", "fs/mod.rs")
        if (candidate := posixpath.join(folder, leaf)) in files
    ]
    return found[0] if len(found) == 1 else None


def _fs_body(
    mod: Match, by_path: Mapping[str, Sequence[Match]], files: Collection[str]
) -> Sequence[Match]:
    """What the scan found in the module's body, or nothing when it is unknown."""
    here = by_path[mod.path]
    inside = [m for m in here if m is not mod and _encloses(mod, m)]
    if any(m.captures.get("MOD") == "fs" for m in inside):
        return inside
    # ``mod fs;`` inside another module would load from a folder not worked out here.
    if any("MOD" in m.captures and _encloses(m, mod) for m in here):
        return []
    target = _module_file(mod.path, files)
    return [] if target is None else by_path.get(target, [])


def _may_bind_fs(use: str) -> bool:
    """True when a ``use`` text could bring in ``fs``, however it is written."""
    return "*" in use or "fs" in use


def _may_import_fs(match: Match) -> bool:
    """True for anything that could make a module's ``fs`` functions another's."""
    if match.rule in {"write-macro-rust", "write-gate-rust"}:
        return True
    argument = match.captures.get("USE", "")
    return match.rule == "write-use-rust" and (
        "VIS" in match.captures or _may_bind_fs(argument)
    )


def is_own_fs(
    call: Match, by_path: Mapping[str, Sequence[Match]], files: Collection[str]
) -> bool:
    """True when a Rust ``fs::`` call surely reaches the repo's own ``fs`` module.

    Anything in doubt is a filesystem write. The call's file has to declare the
    ``mod fs`` itself, without ``cfg``, as its only ``fs`` binding, and the
    module may not import or re-export anything that could write.
    """
    if not call.captures.get("F", "").startswith("fs::"):
        return False
    here = by_path[call.path]
    mods = [
        m for m in here if m.rule == "write-mod-rust" and m.captures.get("OBJ") == "fs"
    ]
    # Any ``use`` of a glob or of something like ``fs``, an item macro or an
    # ``extern crate`` here could bind ``fs``.
    imported = any(
        m.rule == "write-macro-rust" or _may_bind_fs(m.captures.get("USE", ""))
        for m in here
    )
    if len(mods) != 1 or imported or not _visible(mods[0], call, here):
        return False
    gates = (m for m in here if m.rule == "write-gate-rust")
    if any(gate.byte_range == mods[0].byte_range for gate in gates):
        return False
    body = _fs_body(mods[0], by_path, files)
    return bool(body) and not any(map(_may_import_fs, body))
