"""Read a file's declarations from the scan and index them by scope."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.writes.bindings import (
    ALIAS,
    DIRECTIVES,
    FLOW,
    FSIMPORT,
    FSNS,
    LOCAL_KINDS,
    NSIMPORT,
    OBJECT,
    USE,
    Binding,
    ScopedBindings,
)
from agent_practice_sprawl.writes.lexical import Lexical
from agent_practice_sprawl.writes.names import python_bindings, rust_uses
from agent_practice_sprawl.writes.node_fs import node_import
from agent_practice_sprawl.writes.scopes import declaring_scope, scope_tree

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agent_practice_sprawl.readers.matches import Match
_PYTHON_IMPORTS: Final = frozenset({"from", "plain", ALIAS})


def _declarations(match: Match, kind: str) -> dict[str, Binding]:
    captures = match.captures
    name, module = captures.get(OBJECT, ""), captures.get("M", "")
    if kind == FSNS:
        return node_import(match)
    if kind == USE:
        uses = rust_uses(captures.get("USE", ""))
        if "super::*" in captures.get("USE", ""):
            uses["*"] = ["super"]
        return {n: (kind, "::".join(parts), "") for n, parts in uses.items()}
    if kind in {"from", "plain"}:
        return {
            n.partition(".")[0]: (kind, value, module)
            for n, value in python_bindings([match]).items()
        }
    if kind in {NSIMPORT, ALIAS, FSIMPORT, FLOW, *LOCAL_KINDS, *DIRECTIVES}:
        keys = ("NAME", "INIT", "ARG", "TYPES", "M")
        module = "ARG" if "ARG" in captures else module
        value = next((captures[k] for k in keys if captures.get(k)), name)
        return {captures.get("VAR", name): (kind, value, module)}
    return {}


def build_lexical(tagged: list[tuple[Match, str]]) -> Lexical:
    scope_matches = [
        (m.byte_range, kind)
        for m, kind in tagged
        if kind in {"function", "scope"} or kind.startswith("module:")
    ]
    spanned = [(span, role) for span, role in scope_matches if span is not None]
    scopes = scope_tree(spanned)
    declarations: dict[str, ScopedBindings] = {}
    missing: set[str] = set()
    # Read global directives first and assignments last. Both need an owner.
    tagged.sort(key=lambda t: ("SET" in t[0].captures, "DECL" not in t[0].captures))
    for match, kind in tagged:
        bindings = _declarations(match, kind)
        span = match.byte_range
        if span is None:
            missing.update(bindings)
            continue
        role = next((r for r in ("SET", "VAR") if r in match.captures), kind)
        for name, binding in bindings.items():
            by_scope = declarations.setdefault(name, {})
            owner = declaring_scope(scopes, span, role, by_scope)
            directives = [b[0] for _, b in by_scope.get(owner, [])]
            if kind in _PYTHON_IMPORTS and "global" in directives:
                owner = None
            by_scope.setdefault(owner, []).append((span, binding))
    return Lexical(scopes, declarations, missing, len(spanned) != len(scope_matches))


def _scope_kinds(captures: Mapping[str, str]) -> tuple[str, ...]:
    if "FS" in captures:
        return (FSNS,)
    if "M" in captures:
        return ("plain",)
    if "MOD" in captures:
        return (f"module:{captures['MOD']}",)
    scope = "function" if "FUN" in captures else "scope"
    return (scope, "outer") if OBJECT in captures else (scope,)


def binding_kinds(match: Match, kind: str) -> tuple[str, ...]:
    """The roles one match plays: a scope, an import or a declaration."""
    captures = match.captures
    if kind == "scope":
        return _scope_kinds(captures)
    if kind == "local" and ("INIT" in captures or "ARG" in captures):
        return (FLOW,)
    if kind == "local" and "DECL" in captures:
        return (captures["DECL"].split(maxsplit=1)[0],)
    return (kind,)
