"""What a Python or Rust name at a given place refers to."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from agent_practice_sprawl.writes.bindings import (
    LOCAL_KINDS,
    OBJECT,
    Binding,
    ScopedBindings,
    Scopes,
    Span,
)
from agent_practice_sprawl.writes.scopes import ScopeTree, visible_binding

if TYPE_CHECKING:
    from agent_practice_sprawl.readers.matches import Match


@dataclass(frozen=True)
class ScopedNames:
    """The scopes and declarations of one file, and what a name in it sees."""

    # Spans identify scopes within this file. None denotes the file scope.
    scopes: ScopeTree
    declarations: dict[str, ScopedBindings]
    missing: set[str]
    missing_scope: bool
    skip: Span | None = None  # A callback scope, while reading what it is passed.

    def around(self, span: Span | None, name: str) -> Scopes | None:
        """List enclosing scopes, inner first, or None if a needed span is missing."""
        if span is None or self.missing_scope or name in self.missing:
            return None
        # A Rust super glob opens its module to the outer names.
        globs = self.declarations.get("*", {})
        return [
            (scope, "scope" if scope in globs else role)
            for scope, role in self.scopes.around(span)
            if scope != self.skip
        ]

    def resolve(self, match: Match, name: str, *, obj: str = "") -> Binding | None:
        """Resolve a Python or Rust name to its visible import."""
        span, scopes = match.byte_range, self.around(match.byte_range, name)
        if span is None or scopes is None:
            return None
        if obj:
            scopes = [p for i, p in enumerate(scopes) if i == 0 or p[1] != "scope"]
        qualified = not obj and bool(match.captures.get(OBJECT))
        declared = self.declarations.get(name, {})
        if qualified:
            declared = {
                scope: [pair for pair in owned if pair[1][0] != "local"]
                for scope, owned in declared.items()
            }
        binding = visible_binding(scopes, declared, obj, span[0])
        return binding if binding and binding[0] not in LOCAL_KINDS else None
