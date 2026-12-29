"""Whether a TypeScript call reaches Node's fs."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.writes.bindings import FLOW, FSIMPORT, FSNS, SHADOW, Span
from agent_practice_sprawl.writes.node_fs import (
    FS_MODULE,
    destructured_module,
    export_named,
    node_member,
)

if TYPE_CHECKING:
    from agent_practice_sprawl.readers.matches import Match
    from agent_practice_sprawl.writes.lexical import Lexical
_CALLEE: Final = "F"
# Receivers taken for fs when this file never says what they are.
_CONVENTIONAL: Final = frozenset({"fs", "fsp", "fsPromises", "promises"})
# ``{ rm, cp: copy } = d`` and ``= d.promises``.
_DESTRUCTURE: Final = re.compile(
    r"\{(?P<names>[^{}]*)\}\s*(?::[^=]*)?=\s*(?P<source>[\w$]+)"
    r"(?P<promises>\s*\??\.\s*promises)?\s*;?"
)


def is_fs_write(match: Match, lexical: Lexical) -> bool:
    """True when a member call's receiver is Node's fs and has that method."""
    callee = re.sub(r"\s|\?", "", match.captures.get(_CALLEE, ""))
    receiver, _, member = callee.partition(".")
    if receiver.startswith("require("):
        loaded = FS_MODULE.search(receiver)
        own = lexical.resolve_ts(match.byte_range, "require")
        return not own and bool(loaded) and node_member(loaded[1] or "fs", member)
    kind, module, how = lexical.resolve_ts(match.byte_range, receiver) or ("", "", "")
    if kind == FSIMPORT and module in {"promises", "default"}:
        return node_member("fs/promises" if module == "promises" else "fs", member)
    if not kind:
        return receiver in _CONVENTIONAL and node_member("fs", member)
    # A guess from the text of an assignment is trusted for conventional names only.
    trusted = how != FLOW or receiver in _CONVENTIONAL
    return kind == FSNS and trusted and node_member(module, member)


def imported_fs_name(lexical: Lexical, span: Span | None, callee: str) -> str | None:
    """The ``fs`` function a bare call reaches through a named import."""
    binding = lexical.resolve_ts(span, callee)
    if binding is None or binding[0] not in {FSIMPORT, FSNS}:
        return None
    # An inner `const rm = fs.rm` hides the import but still writes.
    imported = lexical.declarations.get(callee, {}).get(None, [])
    found = [binding, *(b for _, b in imported)]
    named = next((b[1] for b in found if b[0] == FSIMPORT), None)
    if named is None and binding[0] == FSNS:
        return destructured_fs_name(lexical, span, callee)
    return named


def destructured_fs_name(
    lexical: Lexical, span: Span | None, callee: str
) -> str | None:
    """The export that ``callee`` was destructured from, off a name bound to fs."""
    if span is None:
        return None
    declared = lexical.declarations.get(callee, {})
    around = [*(scope for scope, _ in lexical.scopes.around(span)), None]
    owned = declared.get(next((s for s in around if s in declared), None), [])
    for at, (_, text, _) in owned:
        if (found := _DESTRUCTURE.fullmatch(text)) is None:
            continue
        source = lexical.resolve_ts(at, found["source"]) or SHADOW
        module = destructured_module(source, promised=bool(found["promises"]))
        if module and (export := export_named(found["names"], module, callee)):
            return export
    return None
