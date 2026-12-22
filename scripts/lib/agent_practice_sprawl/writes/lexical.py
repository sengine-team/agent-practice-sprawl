"""Resolve the names in Python, Rust and TypeScript files from write-rule matches.

``build_lexical`` indexes a file's scopes and declarations. ``Lexical`` then
says what a name at a given place refers to, and ``is_fs_write`` whether a
TypeScript member call reaches Node's fs.
"""

from __future__ import annotations

import math
import re
from bisect import bisect_right
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.astgrep import split_top_level

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from agent_practice_sprawl.astgrep import Match

NSIMPORT: Final = "nsimport"
FSIMPORT: Final = "fsimport"
ALIAS: Final = "alias"
FSNS: Final = "fsns"
FLOW: Final = "flow"
USE: Final = "use"
MOD: Final = "mod"

_OBJECT: Final = "OBJ"
_CALLEE: Final = "F"


def python_bindings(imports: Iterable[Match]) -> dict[str, str]:
    """Read plain and from-import names. A separate rule captures import aliases."""
    bound: dict[str, str] = {}
    for match in imports:
        module = match.captures.get("M", "")
        names = match.captures.get("NAMES", "")
        if not names:
            bound[module] = module
            continue
        joiner = "" if module.endswith(".") else "."
        for name in names.split(","):
            original, _, alias = name.strip().partition(" as ")
            if original and original != "*":
                bound[(alias or original).strip()] = (
                    f"{module}{joiner}{original.strip()}"
                )
    return bound


def rust_uses(argument: str) -> dict[str, list[str]]:
    """Resolve nested Rust use trees, including aliases and self, but not globs."""
    bound: dict[str, list[str]] = {}

    def walk(prefix: list[str], tree: str) -> None:
        tree = tree.strip()
        if tree.endswith("}"):
            head, _, body = tree.partition("{")
            base = prefix + [p for p in head.split("::") if p.strip()]
            for item in split_top_level(body[:-1]):
                walk(base, item)
            return
        path, _, alias = tree.partition(" as ")
        segments = prefix + [p.strip() for p in path.split("::") if p.strip()]
        if segments and segments[-1] == "self":
            segments = segments[:-1]
        if not segments or segments[-1] == "*":
            return
        name = alias.strip() or segments[-1]
        if name != "_":
            bound[name] = segments

    walk([], " ".join(argument.split()))
    return bound


type _Span = tuple[int, int]
type _Binding = tuple[str, str, str]
type _Owned = list[tuple[_Span, _Binding]]
type _ScopedBindings = dict[_Span | None, _Owned]
type _Scopes = list[tuple[_Span, str]]
_SHADOW: Final = ("local", "", "")
_DIRECTIVES: Final = frozenset({"global", "nonlocal"})
_LOCAL_KINDS: Final = frozenset({"local", "outer"})
_PYTHON_IMPORTS: Final = frozenset({"from", "plain", ALIAS})
_FS_MODULE: Final = re.compile(
    r"""["'`](?:node:)?(?:fs|fs-extra|graceful-fs|(fs/promises))["'`]"""
)
# Receivers taken for fs when this file never says what they are.
_CONVENTIONAL: Final = frozenset({"fs", "fsp", "fsPromises", "promises"})
# A declaration that is nothing but Node's fs, not text that merely mentions it.
# An annotation or a cast on the require changes only its type.
_CAST: Final = r"(?:\s+(?:as|satisfies)\s+(?:typeof\s+import\s*\([^()]*\)|[\w$.]+))?"
_LOADS_FS: Final = re.compile(
    r"""(?:import\b[^=]*|[\w$]+\s*(?::[^=]*)?)=\s*(?:await\s+import|require)\s*"""
    r"""\(\s*["'](?:node:)?(?:fs(?:/promises)?|fs-extra|graceful-fs)["']\s*\)"""
    rf"""(?:\.promises)?{_CAST};?"""
)
# ``{ rm, cp: copy } = d`` and ``= d.promises``.
_DESTRUCTURE: Final = re.compile(
    r"\{(?P<names>[^{}]*)\}\s*(?::[^=]*)?=\s*(?P<source>[\w$]+)"
    r"(?P<promises>\s*\??\.\s*promises)?\s*;?"
)
# A name, but not a member after a single dot.
_WORD: Final = re.compile(r"(?<![\w$])(?:(?<=\.\.\.)|(?<!\.))[A-Za-z_$][\w$]*")
_PROMISES: Final = re.compile(rf"\.promises{_CAST}\W*$")
_MAX_ALIASES: Final = 20
# Local declarations rank 1. A foreign import comes from another module.
_IMPORT_RANK: Final = {FSNS: 0, NSIMPORT: 2, "foreign": 3, FSIMPORT: 4}


def _encloses(scope: _Span, span: _Span) -> bool:
    return scope[0] <= span[0] and span[1] <= scope[1]


@dataclass(frozen=True)
class _ScopeTree:
    """A file's scopes, indexed so a lookup visits only the enclosing ones.

    Scopes are syntax nodes, so two of them nest or do not overlap.
    """

    # Ordered by start, an outer scope before the scopes inside it.
    nodes: _Scopes
    starts: list[int]
    parents: list[int]  # The index of the enclosing node, or -1.

    def around(self, span: _Span) -> Iterator[tuple[_Span, str]]:
        """Yield the scopes that enclose ``span``, inner first."""
        at = bisect_right(self.starts, span[0]) - 1
        while at >= 0:
            if _encloses(self.nodes[at][0], span):
                yield self.nodes[at]
            at = self.parents[at]


def _scope_tree(scopes: _Scopes) -> _ScopeTree:
    # Among equal spans the first one given is the innermost.
    order = sorted(
        range(len(scopes)),
        key=lambda i: (scopes[i][0][0], -scopes[i][0][1], -i),
    )
    nodes = [scopes[i] for i in order]
    parents: list[int] = []
    unclosed: list[int] = []
    for at, (span, _) in enumerate(nodes):
        while unclosed and not _encloses(nodes[unclosed[-1]][0], span):
            unclosed.pop()
        parents.append(unclosed[-1] if unclosed else -1)
        unclosed.append(at)
    return _ScopeTree(nodes, [span[0] for span, _ in nodes], parents)


@dataclass(frozen=True)
class Lexical:
    # Spans identify scopes within this file. None denotes the file scope.
    scopes: _ScopeTree
    declarations: dict[str, _ScopedBindings]
    missing: set[str]
    missing_scope: bool
    apis: dict[_Span, set[str]] = field(default_factory=dict[_Span, set[str]])
    skip: _Span | None = None  # A callback scope, while reading what it is passed.

    def _around(self, span: _Span | None, name: str) -> _Scopes | None:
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

    def resolve(self, match: Match, name: str, *, obj: str = "") -> _Binding | None:
        """Resolve a Python or Rust name to its visible import."""
        span, scopes = match.byte_range, self._around(match.byte_range, name)
        if span is None or scopes is None:
            return None
        if obj:
            scopes = [p for i, p in enumerate(scopes) if i == 0 or p[1] != "scope"]
        qualified = not obj and bool(match.captures.get(_OBJECT))
        declared = self.declarations.get(name, {})
        if qualified:
            declared = {
                scope: [pair for pair in owned if pair[1][0] != "local"]
                for scope, owned in declared.items()
            }
        binding = _lookup(scopes, declared, obj, span[0])
        return binding if binding and binding[0] not in _LOCAL_KINDS else None

    def is_local_module(self, match: Match, name: str, depth: int = 0) -> bool:
        """True when a Rust path starting with ``name`` stays inside this crate.

        That is a ``mod`` item, or a ``use`` of one or of a ``crate``, ``self``
        or ``super`` path. An import from another crate is not.
        """
        # A path head is never a local variable, so look it up as a qualified name.
        head = replace(match, captures={_OBJECT: name})
        binding = self.resolve(head, name) if depth < _MAX_ALIASES else None
        span = match.byte_range
        if binding is None or span is None:
            return False
        kind, value, _ = binding
        if kind != USE:
            return kind == MOD
        root, *rest = value.split("::")
        around = self.scopes.around(span)  # A glob does not rename these roles.
        inline = next((s for s, role in around if role.startswith("module:")), None)
        if root == "super" and len(rest) == 1 and inline is not None:
            # Look the name up just outside the inline module, in this file.
            outside = replace(match, byte_range=(inline[0] - 1, inline[1]))
            return self.is_local_module(outside, rest[0], depth + 1)
        if root in {"crate", "self", "super"}:
            return True
        return root != name and self.is_local_module(match, root, depth + 1)

    def resolve_ts(
        self, span: _Span | None, name: str, depth: int = 0
    ) -> _Binding | None:
        """Resolve in the nearest declaring scope. None means no known declaration."""
        if span is None or (scopes := self._around(span, name)) is None:
            return None
        end: float = span[0]
        for scope, role in [*scopes, (None, "")]:
            if owned := self.declarations.get(name, {}).get(scope):
                return self._ts_value(name, scope, owned, end=end, depth=depth)
            if role == "function":
                end = math.inf  # The function may run after any later statement.
        return None

    def _ts_value(
        self, name: str, scope: _Span | None, owned: _Owned, *, end: float, depth: int
    ) -> _Binding | None:
        if fixed := [b for _, b in owned if b[0] != FLOW]:
            best = min(fixed, key=lambda b: _IMPORT_RANK.get(b[0], 1))
            own = best[0] == FSIMPORT and self._from_own_require(owned, depth)
            return _SHADOW if own else best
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
        return _assigned(apis, texts.values())

    def _from_own_require(self, owned: _Owned, depth: int) -> bool:
        """True when a destructured name is loaded by the file's own ``require``."""
        named = {at for at, binding in owned if binding[0] == FSIMPORT}
        return depth < _MAX_ALIASES and any(
            at in named
            and kind == FLOW
            and "require" in _WORD.findall(text)
            and self.resolve_ts(at, "require", depth + 1) is not None
            for at, (kind, text, _) in owned
        )

    def imported_fs_name(self, span: _Span | None, callee: str) -> str | None:
        """The ``fs`` function a bare call reaches through a named import."""
        binding = self.resolve_ts(span, callee)
        if binding is None or binding[0] not in {FSIMPORT, FSNS}:
            return None
        # An inner `const rm = fs.rm` hides the import but still writes.
        imported = self.declarations.get(callee, {}).get(None, [])
        found = [binding, *(b for _, b in imported)]
        named = next((b[1] for b in found if b[0] == FSIMPORT), None)
        if named is None and binding[0] == FSNS:
            return self._destructured_name(span, callee)
        return named

    def _destructured_name(self, span: _Span | None, callee: str) -> str | None:
        """The export that ``callee`` was destructured from, off a name bound to fs."""
        if span is None:
            return None
        declared = self.declarations.get(callee, {})
        around = [*(scope for scope, _ in self.scopes.around(span)), None]
        owned = declared.get(next((s for s in around if s in declared), None), [])
        for at, (_, text, _) in owned:
            if (found := _DESTRUCTURE.fullmatch(text)) is None:
                continue
            source = self.resolve_ts(at, found["source"]) or _SHADOW
            module = _destructured_module(source, promised=bool(found["promises"]))
            if module and (export := _export_named(found["names"], module, callee)):
                return export
        return None

    def _node_apis(self, name: str, at: _Span, text: str, depth: int) -> set[str]:
        """List the Node APIs that a declaration or assignment mentions."""
        passed = name if self.skip else ""  # An argument may reuse the name.
        words = set(_WORD.findall(text)) - ({name} - {passed})
        apis: set[str] = {m[1] or "fs" for m in _FS_MODULE.finditer(text)}
        # An import-equals declaration has its own require token.
        required = "require" in words and not text.startswith("import")
        if required and self.resolve_ts(at, "require", depth):
            apis.clear()
        for word in words:
            # An argument the file never declares keeps its conventional meaning.
            unknown = (FSNS, "fs", "") if word == passed else _SHADOW
            kind, value, _ = self.resolve_ts(at, word, depth) or unknown
            if kind == FSNS:
                apis.add(value)
            elif kind == FSIMPORT or _FS_MODULE.search(value):
                apis.add("fs")  # A named or type-only import still names the API.
        return {"fs/promises"} if apis and _PROMISES.search(text) else apis


def _destructured_module(source: _Binding, *, promised: bool) -> str | None:
    """The fs module a destructure reads, when ``source`` is surely bound to one."""
    kind, value, how = source
    imported = kind == FSIMPORT and value in {"promises", "default"}
    if not imported and (kind != FSNS or how == FLOW):
        return None
    promised = promised or value in {"promises", "fs/promises"}
    return "fs/promises" if promised else "fs"


def _export_named(names: str, module: str, local_name: str) -> str | None:
    """The ``module`` export that a destructure's ``names`` bind to ``local_name``."""
    for item in names.split(","):
        export, _, local = (part.strip() for part in item.partition(":"))
        if (local or export) == local_name and _node_member(module, export):
            return export
    return None


def _assigned(apis: set[str], bindings: Iterable[_Binding]) -> _Binding:
    """What assignments mentioning ``apis`` bind; FLOW marks a guess."""
    if not apis:
        return _SHADOW
    loaded = all(_LOADS_FS.fullmatch(text) for _, text, _ in bindings)
    return (FSNS, "fs" if "fs" in apis else "fs/promises", "" if loaded else FLOW)


def _lookup(
    scopes: _Scopes, declared: _ScopedBindings, obj: str, start: int
) -> _Binding | None:
    for scope, role in scopes:
        owned = declared.get(scope, [])
        directives = {binding[0] for _, binding in owned} & _DIRECTIVES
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


def _visible(owned: _Owned, obj: str, end: float, *, hide: bool) -> _Binding | None:
    hidden = None
    # An import outranks rebindings beside it, such as an ImportError fallback.
    # Otherwise the latest binding wins, and a hoisted Rust use comes last.
    ranked = sorted(owned, key=lambda e: (e[1][0] in _LOCAL_KINDS, -e[0][0]))
    for position, binding in sorted(ranked, key=lambda e: e[1][0] == USE):
        kind, value, _ = binding
        if kind in _DIRECTIVES:
            continue
        if kind == "plain" and obj != value and not obj.startswith(f"{value}."):
            hidden = _SHADOW
        elif kind in {USE, MOD} or position[1] <= end:  # Items are hoisted.
            return binding
        elif hide:
            hidden = _SHADOW
    return hidden


_NODE_ESCAPE: Final = re.compile(
    r"\\(?:u\{0*([0-9a-fA-F]{1,2})\}|u00([0-9a-fA-F]{2})|x([0-9a-fA-F]{2})|([^0-9bfnrtvux\s]))"
)


def _node_token(raw: str) -> str:
    """Decode the escapes that can spell a Node module or export name."""
    return _NODE_ESCAPE.sub(
        lambda m: m[4] or chr(int(m[1] or m[2] or m[3], 16)), raw.strip("\"'")
    )


def _node_import(match: Match) -> dict[str, _Binding]:
    """Classify an import. A named operation keeps its write-fsimport record."""
    name = match.captures[_OBJECT]
    source = _FS_MODULE.fullmatch(f'"{_node_token(match.captures["FS"])}"')
    export = _node_token(match.captures.get("EXPORT", "default"))
    if source is None:
        return {name: ("foreign", "", "")}
    module = source.group(1) or "fs"
    if module == "fs" and export == "promises":
        module, export = "fs/promises", "default"
    if export == "default":
        return {name: (FSNS, module, "")}
    return {} if _node_member(module, export) else {name: _SHADOW}


def _node_member(module: str, member: str) -> bool:
    if module == "fs" and not member.startswith("promises."):
        return member != "createWriteStreamSync"
    chained = module != "fs" and member.startswith("promises.")
    return not chained and not member.endswith(("Sync", "createWriteStream"))


def _declarations(match: Match, kind: str) -> dict[str, _Binding]:
    captures = match.captures
    name, module = captures.get(_OBJECT, ""), captures.get("M", "")
    if kind == FSNS:
        return _node_import(match)
    if kind == MOD:
        return {name: (MOD, name, "")}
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
    if kind in {NSIMPORT, ALIAS, FSIMPORT, FLOW, *_LOCAL_KINDS, *_DIRECTIVES}:
        keys = ("NAME", "INIT", "ARG", "TYPES", "M")
        module = "ARG" if "ARG" in captures else module
        value = next((captures[k] for k in keys if captures.get(k)), name)
        return {captures.get("VAR", name): (kind, value, module)}
    return {}


def _owner(
    scopes: _ScopeTree, span: _Span, role: str, declared: _ScopedBindings
) -> _Span | None:
    for scope, kind in scopes.around(span):
        rules = {
            "outer": span != scope,
            "VAR": kind == "function",
            "SET": scope in declared,
        }
        if rules.get(role, True):
            return scope
    return None


def build_lexical(tagged: list[tuple[Match, str]]) -> Lexical:
    scope_matches = [
        (m.byte_range, kind)
        for m, kind in tagged
        if kind in {"function", "scope"} or kind.startswith("module:")
    ]
    spanned = [(span, role) for span, role in scope_matches if span is not None]
    scopes = _scope_tree(spanned)
    declarations: dict[str, _ScopedBindings] = {}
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
            owner = _owner(scopes, span, role, by_scope)
            directives = [b[0] for _, b in by_scope.get(owner, [])]
            if kind in _PYTHON_IMPORTS and "global" in directives:
                owner = None
            by_scope.setdefault(owner, []).append((span, binding))
    return Lexical(scopes, declarations, missing, len(spanned) != len(scope_matches))


def binding_kinds(match: Match, kind: str) -> tuple[str, ...]:
    captures = match.captures
    if kind == "scope":
        if "FS" in captures:
            return (FSNS,)
        if "M" in captures:
            return ("plain",)
        if "MOD" in captures:
            return (f"module:{captures['MOD']}",)
        scope = "function" if "FUN" in captures else "scope"
        return (scope, "outer") if _OBJECT in captures else (scope,)
    if kind == "local":
        if "INIT" in captures or "ARG" in captures:
            return (FLOW,)
        if "DECL" in captures:
            return (captures["DECL"].split(maxsplit=1)[0],)
    return (kind,)


def is_fs_write(match: Match, lexical: Lexical) -> bool:
    """True when a member call's receiver is Node's fs and has that method."""
    callee = re.sub(r"\s|\?", "", match.captures.get(_CALLEE, ""))
    receiver, _, member = callee.partition(".")
    if receiver.startswith("require("):
        loaded = _FS_MODULE.search(receiver)
        own = lexical.resolve_ts(match.byte_range, "require")
        return not own and bool(loaded) and _node_member(loaded[1] or "fs", member)
    kind, module, how = lexical.resolve_ts(match.byte_range, receiver) or ("", "", "")
    if kind == FSIMPORT and module in {"promises", "default"}:
        return _node_member("fs/promises" if module == "promises" else "fs", member)
    if not kind:
        return receiver in _CONVENTIONAL and _node_member("fs", member)
    # A guess from the text of an assignment is trusted for conventional names only.
    trusted = how != FLOW or receiver in _CONVENTIONAL
    return kind == FSNS and trusted and _node_member(module, member)
