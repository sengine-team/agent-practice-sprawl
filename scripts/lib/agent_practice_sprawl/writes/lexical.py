"""What a TypeScript name at a given place is bound to."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from typing import Final

from agent_practice_sprawl.writes.bindings import (
    FLOW,
    FSIMPORT,
    FSNS,
    NSIMPORT,
    SHADOW,
    Binding,
    Owned,
    Span,
)
from agent_practice_sprawl.writes.node_fs import CAST, FS_MODULE, assigned
from agent_practice_sprawl.writes.scoped_names import ScopedNames

# A name, but not a member after a single dot.
_WORD: Final = re.compile(r"(?<![\w$])(?:(?<=\.\.\.)|(?<!\.))[A-Za-z_$][\w$]*")
_PROMISES: Final = re.compile(rf"\.promises{CAST}\W*$")
_MAX_ALIASES: Final = 20
# Local declarations rank 1. A foreign import comes from another module.
_IMPORT_RANK: Final = {FSNS: 0, NSIMPORT: 2, "foreign": 3, FSIMPORT: 4}


@dataclass(frozen=True)
class Lexical(ScopedNames):
    """Adds what a TypeScript name is bound to, following assignments."""

    apis: dict[Span, set[str]] = field(default_factory=dict[Span, set[str]])
    own_requires: dict[object, bool] = field(default_factory=dict[object, bool])

    def resolve_ts(
        self, span: Span | None, name: str, depth: int = 0
    ) -> Binding | None:
        """Resolve in the nearest declaring scope. None means no known declaration."""
        if span is None or (scopes := self.around(span, name)) is None:
            return None
        end: float = span[0]
        for scope, role in [*scopes, (None, "")]:
            if self.declarations.get(name, {}).get(scope):
                return self._ts_value(name, scope, end=end, depth=depth)
            if role == "function":
                end = math.inf  # The function may run after any later statement.
        return None

    def _ts_value(
        self, name: str, scope: Span | None, *, end: float, depth: int
    ) -> Binding | None:
        owned = self.declarations[name][scope]
        if fixed := [b for _, b in owned if b[0] != FLOW]:
            best = min(fixed, key=lambda b: _IMPORT_RANK.get(b[0], 1))
            own = best[0] == FSIMPORT and self._from_own_require(owned, depth)
            return SHADOW if own else best
        texts = {at: binding for at, binding in owned if at[1] <= end}
        if name == "require" and "createRequire" in str(texts.values()):
            return None
        apis: set[str] = set()
        for at, (_, text, source) in texts.items():
            if at not in self.apis and depth < _MAX_ALIASES:
                self.apis[at] = set()  # Ends a cycle of assignments.
                skip = scope if source == "ARG" else None
                view = replace(self, skip=skip)
                self.apis[at] = view._node_apis(name, skip or at, text, depth + 1)
            apis |= self.apis.get(at, set())
        return assigned(apis, texts.values())

    def _from_own_require(self, owned: Owned, depth: int) -> bool:
        """True when a destructured name is loaded by the file's own ``require``."""
        # ``owned`` is one name's declarations in one scope, so its id is that pair.
        if (key := (id(owned), self.skip)) not in self.own_requires:
            named = {at for at, binding in owned if binding[0] == FSIMPORT}
            self.own_requires[key] = depth < _MAX_ALIASES and any(
                at in named
                and kind == FLOW
                and "require" in _WORD.findall(text)
                and self.resolve_ts(at, "require", depth + 1) is not None
                for at, (kind, text, _) in owned
            )
        return self.own_requires[key]

    def _node_apis(self, name: str, at: Span, text: str, depth: int) -> set[str]:
        """List the Node APIs that a declaration or assignment mentions."""
        passed = name if self.skip else ""  # An argument may reuse the name.
        words = set(_WORD.findall(text)) - ({name} - {passed})
        apis: set[str] = {m[1] or "fs" for m in FS_MODULE.finditer(text)}
        # An import-equals declaration has its own require token.
        required = "require" in words and not text.startswith("import")
        if required and self.resolve_ts(at, "require", depth):
            apis.clear()
        for word in words:
            # An argument the file never declares keeps its conventional meaning.
            unknown = (FSNS, "fs", "") if word == passed else SHADOW
            kind, value, _ = self.resolve_ts(at, word, depth) or unknown
            if kind == FSNS:
                apis.add(value)
            elif kind == FSIMPORT or FS_MODULE.search(value):
                apis.add("fs")  # A named or type-only import still names the API.
        return {"fs/promises"} if apis and _PROMISES.search(text) else apis
