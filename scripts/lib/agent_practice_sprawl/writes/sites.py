"""Resolve file, environment, SQL and attribute writes from the shared scan.

``rules/writes`` supplies raw candidates and helper matches. File paths come
from literals, literal-only Path expressions or module constants. Environment
targets are variable names. SQL targets are lowercased table names and count
only for the configured SQL callees. Unreadable targets are ``?``.

Python attribute writes need a binding to a repo module or package, TypeScript
ones a relative namespace import. A TypeScript filesystem write counts when its
receiver is Node's fs under any name, or a conventional name never declared. Rust
writes need a cross-file static in the same Cargo target, C++ writes a variable
that another file defines.
"""

from __future__ import annotations

import math
import posixpath
import re
import shlex
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.astgrep import split_top_level

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

    from agent_practice_sprawl.astgrep import Match

WRITE_PREFIX: Final = "write-"
KINDS: Final[tuple[str, ...]] = ("fs", "env", "sql", "attr")
UNRESOLVED: Final = "?"
CONST: Final = "const"
NSIMPORT: Final = "nsimport"
FSIMPORT: Final = "fsimport"
ALIAS: Final = "alias"
NSVAR: Final = "nsvar"
NS: Final = "ns"
CALL: Final = "call"
USE: Final = "use"
FSNS: Final = "fsns"
FLOW: Final = "flow"
STATIC: Final = "static"
IMPORT_PYTHON: Final = "import-python"

_TARGET: Final = "T"
_NAME: Final = "N"
_CALLEE: Final = "F"
_OBJECT: Final = "OBJ"
_ATTRIBUTE: Final = "ATTR"
_COMMAND: Final = "CMD"
# Commands whose last argument is the path they write; the rest write their first.
_LAST_ARGUMENT: Final = frozenset({"mv", "cp", "ln", "install"})
_STRING: Final = re.compile(
    r"""^(?:[rRbBuU]{0,2}|r\#*)(?P<q>'''|\"\"\"|'|"|`)(?P<body>.*)(?P=q)\#*$""", re.S
)
_PATH_CALL: Final = re.compile(
    r"^(?:pathlib\.)?(?:Pure)?Path\((?P<arg>.*)\)$|^(?:std::path::)?Path(?:Buf)?::new\((?P<rarg>.*)\)$",
    re.S,
)
# A slash outside string literals: the text after it holds only closed quotes.
_SLASH: Final = re.compile(r"""/(?=(?:[^'"]|'[^']*'|"[^"]*")*\Z)""")
_IDENTIFIER: Final = re.compile(r"^[A-Za-z_]\w*$")
_SHELL_UNSAFE: Final = re.compile(r"[$`*?\[]")
_SQL_TABLE: Final = re.compile(
    r"""\b(?:insert\s+(?:or\s+\w+\s+)?into|replace\s+into|update(?:\s+or\s+\w+)?|delete\s+from"""
    r"""|(?:create|drop|alter)\s+(?:(?:temp|temporary|virtual)\s+)?(?:table|view)"""
    r"""(?:\s+if\s+(?:not\s+)?exists)?)\s+[`"\[]?(?P<table>[\w.]+)""",
    re.I | re.S,
)
_CALLEE_SPLIT: Final = re.compile(r"\.|::|->")
_SECOND: Final = "U"
_FS_1: Final = "writeFile|appendFile|mkdir|mkdtemp|rm|rmdir|unlink|createWriteStream"
_FS_FIRST: Final = re.compile(f"{_FS_1}|truncate")
_FS_SECOND: Final = frozenset({"rename", "copyFile", "cp", "symlink", "link"})
_RUST_ROOTS: Final = frozenset({"lib", "main", "mod"})
_JS_SUFFIXES: Final = tuple(f".{m}{x}s" for m in ("", "c", "m") for x in "jt")
_TS_SUFFIXES: Final = (".d.ts", ".tsx", ".jsx", *_JS_SUFFIXES)


@dataclass(frozen=True, order=True)
class WriteSite:
    """One write: its file, 1-based line, kind and target, or ``?`` for the target."""

    path: str
    line: int
    kind: str
    target: str


def rule_parts(rule: str) -> tuple[str, str] | None:
    """``write-fs-python`` gives ``("fs", "python")``; other rule ids give ``None``."""
    if not rule.startswith(WRITE_PREFIX):
        return None
    kind, _, language = rule.removeprefix(WRITE_PREFIX).partition("-")
    return (kind, language) if language else None


def string_literal(text: str) -> str | None:
    """Extract a plain literal, excluding interpolated strings."""
    found = _STRING.match(text.strip())
    if found is None or text.lstrip().startswith(("f", "F")):
        return None
    body, quote = found.group("body"), found.group("q")
    if quote in body or (quote == "`" and "${" in body):
        return None
    return body


def _part(text: str, constants: Mapping[str, str]) -> str | None:
    literal = string_literal(text)
    if literal is not None:
        return literal
    if _IDENTIFIER.match(text):
        return constants.get(text)
    call = _PATH_CALL.match(text)
    if call is None:
        return None
    return _part((call.group("arg") or call.group("rarg") or "").strip(), constants)


def path_value(text: str, constants: Mapping[str, str]) -> str | None:
    """The path a literal, a ``Path`` of literals or a known constant names."""
    parts = [_part(p.strip(), constants) for p in _SLASH.split(text)]
    if None in parts:
        return None
    return "/".join(p for p in parts if p)


def _repo_path(path: str | None) -> str:
    if not path:
        return UNRESOLVED
    path = posixpath.normpath(path)
    return path.removeprefix("./") if path != "." else UNRESOLVED


def _shell_word(word: str) -> str | None:
    literal = string_literal(word) if word[:1] in "'\"" else word
    if literal is None or _SHELL_UNSAFE.search(literal):
        return None
    return literal


def _command_target(command: str) -> str:
    try:
        words = shlex.split(command, comments=True)
    except ValueError:
        return UNRESOLVED
    args = [w for w in words[1:] if not w.startswith("-")]
    if not args:
        return UNRESOLVED
    target = args[-1] if words[0] in _LAST_ARGUMENT else args[0]
    return _repo_path(_shell_word(target))


def fs_target(match: Match, language: str, constants: Mapping[str, str]) -> str:
    """The repo-relative path a file write names, or ``?``."""
    if _COMMAND in match.captures:
        return _command_target(match.captures[_COMMAND])
    text = match.captures.get(_TARGET, "")
    if language == "bash":
        return _repo_path(_shell_word(text))
    return _repo_path(path_value(text, constants))


def env_target(match: Match, constants: Mapping[str, str]) -> str:
    """The environment variable a write names, or ``?``."""
    name = match.captures.get(_NAME)
    if name:
        return name
    text = match.captures.get(_TARGET, "")
    literal = string_literal(text)
    if literal is None and _IDENTIFIER.match(text):
        literal = constants.get(text)
    return literal or UNRESOLVED


def sql_table(statement: str) -> str:
    """The table a SQL write statement writes, lowercased, or ``?``."""
    found = _SQL_TABLE.search(statement)
    return found.group("table").lower() if found else UNRESOLVED


def is_sql_call(callee: str, sql_calls: Collection[str], language: str) -> bool:
    """True when the callee's last name is a SQL call; Bash rules name the tool."""
    return language == "bash" or _CALLEE_SPLIT.split(callee)[-1] in sql_calls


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


def python_repo_module(
    module: str,
    importer: str,
    files: Collection[str],
    roots: Iterable[str] = (),
    *,
    namespace: bool = True,
) -> bool:
    """Resolve the full module, confining relative imports to the repository.

    Attribute owners must be files or regular packages. Namespace packages
    are valid only when resolving imports.
    """
    folder = posixpath.dirname(importer)
    name = module.lstrip(".")
    dots = len(module) - len(name)
    if dots:
        depth = len([p for p in folder.split("/") if p])
        if dots - 1 > depth:
            return False
        for _ in range(dots - 1):
            folder = posixpath.dirname(folder)
        bases = [folder]
    else:
        bases = [folder, *roots, "src", ""]
    parts = [p for p in name.split(".") if p]
    for base in dict.fromkeys(bases):
        if not parts:
            if dots and _python_package(base, files, namespace=namespace):
                return True
            continue
        stem = posixpath.join(base, *parts)
        if f"{stem}.py" in files or _python_package(stem, files, namespace=namespace):
            return True
    return False


def _python_package(folder: str, files: Collection[str], *, namespace: bool) -> bool:
    """True when ``folder`` is a package: regular, or namespace if allowed."""
    if posixpath.join(folder, "__init__.py") in files:
        return True
    if not namespace:
        return False
    prefix = f"{folder}/" if folder else ""
    return any(
        f.startswith(prefix) and f.endswith(".py") and "/" not in f[len(prefix) :]
        for f in files
    )


def _python_owner(match: Match, context: _FileContext) -> str | None:
    obj = match.captures.get(_OBJECT, "")
    head = obj.partition(".")[0]
    binding = context.lexical.resolve(match, head, obj=obj)
    if binding is None:
        return None
    kind, bound, source = binding
    owner = obj if kind == "plain" else bound + obj[len(head) :]
    files, roots = context.repo.files, context.repo.python_roots
    known = python_repo_module(bound, match.path, files, roots) or (
        source != bound
        and python_repo_module(source, match.path, files, roots, namespace=False)
    )
    return owner if known else None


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


def rust_module(path: str) -> list[str]:
    """The module a Rust file is, from its path under the last ``src``."""
    parts = path.removesuffix(".rs").split("/")
    if "src" in parts:
        parts = parts[len(parts) - parts[::-1].index("src") :]
    if len(parts) >= 2 and parts[0] == "bin":
        parts = parts[2:]
    if parts and parts[-1] in _RUST_ROOTS:
        parts = parts[:-1]
    return ["crate", *parts]


def rust_crate(path: str, files: Collection[str]) -> str:
    """Prefer the nearest Cargo.toml, then the parent of the last src directory."""
    folder = posixpath.dirname(path)
    while folder:
        if posixpath.join(folder, "Cargo.toml") in files:
            return folder
        folder = posixpath.dirname(folder)
    if "Cargo.toml" in files:
        return ""
    return path.rpartition("/src/")[0]


def rust_target(path: str, files: Collection[str]) -> str:
    """Distinguish library statics from main, build, binary and auxiliary targets."""
    package = rust_crate(path, files)
    prefix = f"{package}/" if package else ""
    rel = path.removeprefix(prefix)
    parts = rel.split("/")
    if parts[:2] == ["src", "bin"] and len(parts) >= 3:
        return f"{package}:bin:{parts[2].removesuffix('.rs')}"
    if rel == "build.rs":
        return f"{package}:build"
    if parts[0] in {"examples", "tests", "benches"} and len(parts) >= 2:
        kind = {"examples": "example", "tests": "test", "benches": "bench"}[parts[0]]
        return f"{package}:{kind}:{parts[1].removesuffix('.rs')}"
    lib = f"{prefix}src/lib.rs" in files
    main = f"{prefix}src/main.rs" in files
    if rel == "src/main.rs" or (not lib and main and parts[:1] == ["src"]):
        return f"{package}:bin:main"
    return f"{package}:lib"


def rust_absolute(segments: list[str], here: list[str]) -> list[str]:
    """Resolve a leading ``self`` or ``super`` against this file's module."""
    if segments[:1] == ["self"]:
        return here + segments[1:]
    if segments[:1] != ["super"]:
        return segments
    base = here
    while segments[:1] == ["super"]:
        base, segments = base[:-1] or base, segments[1:]
    return base + segments


def _rust_owner(match: Match, obj: str, name: str, context: _FileContext) -> str | None:
    segments = [*obj.split("::"), name] if obj else [name]
    if segments[0] not in {"crate", "self", "super"}:
        binding = context.lexical.resolve(match, segments[0])
        if binding is None or binding[0] != USE:
            return None
        segments = binding[1].split("::") + segments[1:]
    span = match.byte_range
    if (span is None or context.lexical.missing_scope) and segments[0] != "crate":
        return None
    inline = [
        role[7:]
        for scope, role in reversed(context.lexical.scopes)
        if role.startswith("module:") and span and _encloses(scope, span)
    ]
    segments = rust_absolute(segments, [*rust_module(context.path), *inline])
    target = rust_target(context.path, context.repo.files)
    declared = context.repo.rust_statics.get((target, "::".join(segments)))
    if declared is None or declared == context.path:
        return None
    return "::".join(segments[:-1]) or None


def attr_target(match: Match, language: str, context: _FileContext) -> str | None:
    """The module a reported attribute write changes, if identifiable."""
    obj = match.captures.get(_OBJECT, "")
    attribute = match.captures.get(_ATTRIBUTE, "")
    if language == "python":
        return _python_owner(match, context)
    if language in {"ts", "tsx"}:
        binding = context.lexical.resolve_ts(match.byte_range, obj)
        if binding is None or binding[0] != NSIMPORT:
            return None
        return _ts_module(binding[1], match.path, context.repo.files)
    if language == "rust":
        return _rust_owner(match, obj, attribute, context)
    if language == "cpp":
        qualified = f"{obj}::{attribute}" if obj else attribute
        definers = context.repo.cpp_vars.get(qualified, frozenset())
        if not definers or match.path in definers:
            return None
        return qualified.rsplit("::", 1)[0] or None
    return obj or None


@dataclass(frozen=True)
class _FileContext:
    constants: dict[str, str]
    lexical: _Lexical
    path: str
    repo: _Repo


def rust_statics(
    matches: Iterable[Match], files: Collection[str] = ()
) -> dict[tuple[str, str], str]:
    """Index mutable statics by Cargo target and fully qualified path."""
    declared: dict[tuple[str, str], str] = {}
    for match in matches:
        if (rule_parts(match.rule) or ("", ""))[0] != STATIC:
            continue
        module = rust_module(match.path)
        inline = match.captures.get("MOD", "")
        name = match.captures.get("NAME", "")
        qualified = "::".join([*module, *([inline] if inline else []), name])
        declared[(rust_target(match.path, files), qualified)] = match.path
    return declared


@dataclass(frozen=True)
class _CppNamespace:
    start: int
    end: int
    name: str


def _cpp_namespaces(matches: Iterable[Match]) -> dict[str, list[_CppNamespace]]:
    """The named namespaces in each C++ file, with their line spans."""
    found: dict[str, list[_CppNamespace]] = {}
    for match in matches:
        if (rule_parts(match.rule) or ("", ""))[0] != NS:
            continue
        name = match.captures.get("NS", "")
        if not name:
            continue
        end = match.line + match.captures.get("DEF", "").count("\n")
        found.setdefault(match.path, []).append(_CppNamespace(match.line, end, name))
    return found


def _cpp_qualified(
    match: Match, namespaces: Mapping[str, Sequence[_CppNamespace]]
) -> str:
    """``outer::inner::level`` for the variable ``match`` declares."""
    obj = match.captures.get(_OBJECT, "")
    attr = match.captures.get(_ATTRIBUTE, "")
    around = namespaces.get(match.path, ())
    enclosing = [n for n in around if n.start <= match.line <= n.end]
    if enclosing:
        enclosing.sort(key=lambda n: (n.start, -n.end))
        return "::".join([*(n.name for n in enclosing), attr])
    return f"{obj}::{attr}" if obj else attr


def cpp_variables(matches: Iterable[Match]) -> dict[str, frozenset[str]]:
    """Map each fully qualified C++ namespace variable to the files that define it."""
    found = list(matches)
    namespaces = _cpp_namespaces(found)
    declared: dict[str, set[str]] = {}
    for match in found:
        if (rule_parts(match.rule) or ("", ""))[0] != NSVAR:
            continue
        name = _cpp_qualified(match, namespaces)
        declared.setdefault(name, set()).add(match.path)
    return {n: frozenset(p) for n, p in declared.items()}


def _ts_module(source: str, importer: str, files: Collection[str]) -> str | None:
    """The repo file a relative TypeScript import names, without its suffix."""
    stem = posixpath.normpath(posixpath.join(posixpath.dirname(importer), source))
    if stem.startswith("../") or stem == "..":
        return None
    base = re.sub(r"\.(js|jsx|mjs|cjs|ts|tsx|mts|cts)$", "", stem)
    for suffix in _TS_SUFFIXES:
        if f"{base}{suffix}" in files or f"{base}/index{suffix}" in files:
            return stem
    return None


@dataclass(frozen=True)
class _Repo:
    files: frozenset[str]
    python_roots: tuple[str, ...]
    rust_statics: Mapping[tuple[str, str], str]
    cpp_vars: Mapping[str, frozenset[str]]


def _constants(raw: Mapping[str, str]) -> dict[str, str]:
    """The path each module constant names, through other literal constants."""
    literals = {n: string_literal(v) for n, v in raw.items()}
    plain = {n: v for n, v in literals.items() if v is not None}
    constants = {n: path_value(v, plain) for n, v in raw.items()}
    return {n: v for n, v in constants.items() if v is not None}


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
_LOADS_FS: Final = re.compile(
    r"""(?:import\b[^=]*|[\w$]+\s*)=\s*(?:await\s+import|require)\s*"""
    r"""\(\s*["'](?:node:)?fs(?:/promises)?["']\s*\)(?:\.promises)?;?"""
)
# A name, but not a member after a single dot.
_WORD: Final = re.compile(r"(?<![\w$])(?:(?<=\.\.\.)|(?<!\.))[A-Za-z_$][\w$]*")
_PROMISES: Final = re.compile(r"\.promises\W*$")
_MAX_ALIASES: Final = 20
# Local declarations rank 1. A foreign import comes from another module.
_IMPORT_RANK: Final = {FSNS: 0, NSIMPORT: 2, "foreign": 3, FSIMPORT: 4}


def _encloses(scope: _Span, span: _Span) -> bool:
    return scope[0] <= span[0] and span[1] <= scope[1]


@dataclass(frozen=True)
class _Lexical:
    # Spans identify scopes within this file. None denotes the file scope.
    scopes: _Scopes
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
            for scope, role in self.scopes
            if _encloses(scope, span) and scope != self.skip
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

    def resolve_ts(
        self, span: _Span | None, name: str, depth: int = 0
    ) -> _Binding | None:
        """Resolve in the nearest declaring scope. None means no known declaration."""
        if span is None or (scopes := self._around(span, name)) is None:
            return None
        end: float = span[0]
        for scope, role in [*scopes, (None, "")]:
            if owned := self.declarations.get(name, {}).get(scope):
                return self._ts_value(name, scope, owned, end, depth)
            if role == "function":
                end = math.inf  # The function may run after any later statement.
        return None

    def _ts_value(
        self, name: str, scope: _Span | None, owned: _Owned, end: float, depth: int
    ) -> _Binding | None:
        if fixed := [b for _, b in owned if b[0] != FLOW]:
            return min(fixed, key=lambda b: _IMPORT_RANK.get(b[0], 1))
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
        elif kind == USE or position[1] <= end:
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
    scopes: _Scopes, span: _Span, role: str, declared: _ScopedBindings
) -> _Span | None:
    for scope, kind in scopes:
        rules = {
            "outer": span != scope,
            "VAR": kind == "function",
            "SET": scope in declared,
        }
        if _encloses(scope, span) and rules.get(role, True):
            return scope
    return None


def _lexical(tagged: list[tuple[Match, str]]) -> _Lexical:
    scope_matches = [
        (m.byte_range, kind)
        for m, kind in tagged
        if kind in {"function", "scope"} or kind.startswith("module:")
    ]
    scopes = [(span, role) for span, role in scope_matches if span is not None]
    scopes.sort(key=lambda item: item[0][1] - item[0][0])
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
    return _Lexical(scopes, declarations, missing, len(scopes) != len(scope_matches))


def _binding_kinds(match: Match, kind: str) -> tuple[str, ...]:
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


def _context(path: str, path_matches: Sequence[Match], repo: _Repo) -> _FileContext:
    tagged: list[tuple[Match, str]] = []
    raw: dict[str, str] = {}
    for match in path_matches:
        parts = rule_parts(match.rule)
        if parts is not None:
            tagged.extend((match, kind) for kind in _binding_kinds(match, parts[0]))
            if parts[0] == CONST:
                raw[match.captures.get("NAME", "")] = match.captures.get("VAL", "")
        elif match.rule == IMPORT_PYTHON and match.captures.get("NAMES"):
            tagged.append((match, "from"))
    return _FileContext(_constants(raw), _lexical(tagged), path, repo)


def _call_target(match: Match, context: _FileContext) -> str | None:
    """The path a call through a named ``fs`` import writes, or ``None``."""
    callee = match.captures.get(_CALLEE, "")
    binding = context.lexical.resolve_ts(match.byte_range, callee)
    if binding is None or binding[0] not in {FSIMPORT, FSNS}:
        return None
    # An inner `const rm = fs.rm` hides the import but still writes.
    imported = context.lexical.declarations.get(callee, {}).get(None, [])
    found = [binding, *(b for _, b in imported)]
    names = [b[1] for b in found if b[0] == FSIMPORT]
    if not names:
        return None
    first = _FS_FIRST.fullmatch(original := names[0].removesuffix("Sync"))
    if first is None and original not in _FS_SECOND:
        return None
    text = match.captures.get(_TARGET if first else _SECOND, "")
    return _repo_path(path_value(text, context.constants))


def _is_fs_write(match: Match, lexical: _Lexical) -> bool:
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


def _target(
    match: Match,
    kind: str,
    language: str,
    context: _FileContext,
    sql_calls: Collection[str],
) -> str | None:
    """A site's target, ``?`` when unreadable, ``None`` when the match is no site."""
    if kind == CALL:
        return _call_target(match, context)
    if kind == "fs":
        if language in {"ts", "tsx"} and not _is_fs_write(match, context.lexical):
            return None
        return fs_target(match, language, context.constants)
    if kind == "env":
        return env_target(match, context.constants)
    if kind == "sql":
        if not is_sql_call(match.captures.get(_CALLEE, ""), sql_calls, language):
            return None
        return sql_table(match.captures.get(_TARGET, ""))
    return attr_target(match, language, context)


def write_sites(
    matches: Sequence[Match],
    sql_calls: Collection[str],
    repo_files: Iterable[str],
    python_roots: Iterable[str] = (),
) -> list[WriteSite]:
    """Return one site per match, including repeated writes on the same line."""
    files = frozenset(repo_files)
    statics, cpp = rust_statics(matches, files), cpp_variables(matches)
    repo = _Repo(files, tuple(python_roots), statics, cpp)
    by_path: dict[str, list[Match]] = {}
    for match in matches:
        if match.rule.startswith(WRITE_PREFIX) or match.rule == IMPORT_PYTHON:
            by_path.setdefault(match.path, []).append(match)
    sites: list[WriteSite] = []
    for path, path_matches in by_path.items():
        context = None
        for match in path_matches:
            parts = rule_parts(match.rule)
            if parts is None or parts[0] not in {*KINDS, CALL}:
                continue
            if context is None:
                context = _context(path, path_matches, repo)
            target = _target(match, parts[0], parts[1], context, sql_calls)
            if target is not None:
                kind = "fs" if parts[0] == CALL else parts[0]
                sites.append(WriteSite(path, match.line, kind, target))
    return sorted(sites)
