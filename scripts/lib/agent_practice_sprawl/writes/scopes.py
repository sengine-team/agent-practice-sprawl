"""The scopes of a file, and which declaration a place in it sees."""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass
from typing import TYPE_CHECKING

from agent_practice_sprawl.writes.bindings import (
    DIRECTIVES,
    LOCAL_KINDS,
    SHADOW,
    USE,
    Binding,
    Owned,
    ScopedBindings,
    Scopes,
    Span,
)

if TYPE_CHECKING:
    from collections.abc import Iterator


def encloses(scope: Span, span: Span) -> bool:
    return scope[0] <= span[0] and span[1] <= scope[1]


@dataclass(frozen=True)
class ScopeTree:
    """A file's scopes, indexed so a lookup visits only the enclosing ones.

    Scopes are syntax nodes, so two of them nest or do not overlap.
    """

    # Ordered by start, an outer scope before the scopes inside it.
    nodes: Scopes
    starts: list[int]
    parents: list[int]  # The index of the enclosing node, or -1.

    def around(self, span: Span) -> Iterator[tuple[Span, str]]:
        """Yield the scopes that enclose ``span``, inner first."""
        at = bisect_right(self.starts, span[0]) - 1
        while at >= 0:
            if encloses(self.nodes[at][0], span):
                yield self.nodes[at]
            at = self.parents[at]


def scope_tree(scopes: Scopes) -> ScopeTree:
    # Among equal spans the first one given is the innermost.
    order = sorted(
        range(len(scopes)),
        key=lambda i: (scopes[i][0][0], -scopes[i][0][1], -i),
    )
    nodes = [scopes[i] for i in order]
    parents: list[int] = []
    unclosed: list[int] = []
    for at, (span, _) in enumerate(nodes):
        while unclosed and not encloses(nodes[unclosed[-1]][0], span):
            unclosed.pop()
        parents.append(unclosed[-1] if unclosed else -1)
        unclosed.append(at)
    return ScopeTree(nodes, [span[0] for span, _ in nodes], parents)


def visible_binding(
    scopes: Scopes, declared: ScopedBindings, obj: str, start: int
) -> Binding | None:
    for scope, role in scopes:
        owned = declared.get(scope, [])
        directives = {binding[0] for _, binding in owned} & DIRECTIVES
        hide = bool(obj) and not directives and role == "function"
        if found := _visible(owned, obj, start, hide=hide):
            return found
        if role.startswith("module:"):
            return None
        if "global" in directives:
            break
    deferred = obj and any(role == "function" for _, role in scopes)
    end = math.inf if deferred else start
    return _visible(declared.get(None, []), obj, end, hide=False)


def _visible(owned: Owned, obj: str, end: float, *, hide: bool) -> Binding | None:
    hidden = None
    # An import outranks rebindings beside it, such as an ImportError fallback.
    # Otherwise the latest binding wins, and a hoisted Rust use comes last.
    ranked = sorted(owned, key=lambda e: (e[1][0] in LOCAL_KINDS, -e[0][0]))
    for position, binding in sorted(ranked, key=lambda e: e[1][0] == USE):
        kind, value, _ = binding
        if kind in DIRECTIVES:
            continue
        if kind == "plain" and obj != value and not obj.startswith(f"{value}."):
            hidden = SHADOW
        elif kind == USE or position[1] <= end:
            return binding
        elif hide:
            hidden = SHADOW
    return hidden


def declaring_scope(
    scopes: ScopeTree, span: Span, role: str, declared: ScopedBindings
) -> Span | None:
    for scope, kind in scopes.around(span):
        rules = {
            "outer": span != scope,
            "VAR": kind == "function",
            "SET": scope in declared,
        }
        if rules.get(role, True):
            return scope
    return None
