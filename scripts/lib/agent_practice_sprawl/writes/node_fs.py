"""Node's fs modules: their names, their exports, and what binds them."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.writes.bindings import (
    FLOW,
    FSIMPORT,
    FSNS,
    OBJECT,
    SHADOW,
    Binding,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from agent_practice_sprawl.readers.matches import Match
FS_MODULE: Final = re.compile(
    r"""["'`](?:node:)?(?:fs|fs-extra|graceful-fs|(fs/promises))["'`]"""
)
# A declaration that is nothing but Node's fs, not text that merely mentions it.
# An annotation or a cast on the require changes only its type.
CAST: Final = r"(?:\s+(?:as|satisfies)\s+(?:typeof\s+import\s*\([^()]*\)|[\w$.]+))?"
_LOADS_FS: Final = re.compile(
    r"""(?:import\b[^=]*|[\w$]+\s*(?::[^=]*)?)=\s*(?:await\s+import|require)\s*"""
    r"""\(\s*["'](?:node:)?(?:fs(?:/promises)?|fs-extra|graceful-fs)["']\s*\)"""
    rf"""(?:\.promises)?{CAST};?"""
)


def destructured_module(source: Binding, *, promised: bool) -> str | None:
    """The fs module a destructure reads, when ``source`` is surely bound to one."""
    kind, value, how = source
    imported = kind == FSIMPORT and value in {"promises", "default"}
    if not imported and (kind != FSNS or how == FLOW):
        return None
    promised = promised or value in {"promises", "fs/promises"}
    return "fs/promises" if promised else "fs"


def export_named(names: str, module: str, local_name: str) -> str | None:
    """The ``module`` export that a destructure's ``names`` bind to ``local_name``."""
    for item in names.split(","):
        export, _, local = (part.strip() for part in item.partition(":"))
        if (local or export) == local_name and node_member(module, export):
            return export
    return None


def assigned(apis: set[str], bindings: Iterable[Binding]) -> Binding:
    """What assignments mentioning ``apis`` bind; FLOW marks a guess."""
    if not apis:
        return SHADOW
    loaded = all(_LOADS_FS.fullmatch(text) for _, text, _ in bindings)
    return (FSNS, "fs" if "fs" in apis else "fs/promises", "" if loaded else FLOW)


_NODE_ESCAPE: Final = re.compile(
    r"\\(?:u\{0*([0-9a-fA-F]{1,2})\}|u00([0-9a-fA-F]{2})|x([0-9a-fA-F]{2})|([^0-9bfnrtvux\s]))"
)


def _node_token(raw: str) -> str:
    """Decode the escapes that can spell a Node module or export name."""
    return _NODE_ESCAPE.sub(
        lambda m: m[4] or chr(int(m[1] or m[2] or m[3], 16)), raw.strip("\"'")
    )


def node_import(match: Match) -> dict[str, Binding]:
    """Classify an import. A named operation keeps its write-fsimport record."""
    name = match.captures[OBJECT]
    source = FS_MODULE.fullmatch(f'"{_node_token(match.captures["FS"])}"')
    export = _node_token(match.captures.get("EXPORT", "default"))
    if source is None:
        return {name: ("foreign", "", "")}
    module = source.group(1) or "fs"
    if module == "fs" and export == "promises":
        module, export = "fs/promises", "default"
    if export == "default":
        return {name: (FSNS, module, "")}
    return {} if node_member(module, export) else {name: SHADOW}


def node_member(module: str, member: str) -> bool:
    if module == "fs" and not member.startswith("promises."):
        return member != "createWriteStreamSync"
    chained = module != "fs" and member.startswith("promises.")
    return not chained and not member.endswith(("Sync", "createWriteStream"))
