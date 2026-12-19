"""Write sites: the ``write-*`` matches of the shared scan, each with a kind and a target.

``rules/writes`` matches file, environment, SQL and attribute writes in Python,
TypeScript, Rust, C++ and Bash. Each rule id is ``write-<kind>-<language>``.
Helper rules give no site: ``write-const-*`` records a module constant bound
to a literal, ``write-nsimport-*`` a TypeScript namespace import,
``write-fsimport-*`` a TypeScript named import from ``fs``, ``write-call-*``
a TypeScript call through a bare name, ``write-alias-*`` a Python
``import a as b``, ``write-nsvar-*`` a C++ namespace variable this file
defines, ``write-ns-*`` a C++ namespace and its span, ``write-use-*`` a Rust
``use`` and ``write-static-*`` a Rust static this file declares. A target is
read only from literals, never by data flow:

- ``fs``: a string literal, a ``Path`` built from literals, or a module
  constant holding one, relative to the repo root.
- ``env``: the variable name.
- ``sql``: the table the statement writes, lowercased. Only callees whose last
  name is in ``[writes] sql_calls`` count.
- ``attr``: the module that defines the attribute, as imported. An attribute
  write on a name no import binds is a local object and gives no site. So is
  a Python write whose import source is not a repo file or package, a
  TypeScript write through a namespace import of no repo file, a Rust write
  that reaches no ``static mut`` another file of the same Cargo target
  declares, and a C++ write to a namespace variable no other repo file
  defines. Rust paths are resolved through ``use``, ``self`` and ``super``
  before they are looked up by qualified path in the same Cargo target.
  C++ names keep every enclosing namespace.
  A Python module is a repo file when it lies under the importing file's
  folder, ``src``, the repo root or a ``[graph] python_roots`` entry; a
  relative import is resolved from the importing file.

A TypeScript file write through a bare callee, such as ``removePath("out")``,
is a site only when a named ``fs`` import binds that name to a function that
writes, under its own name or an alias.

A target that cannot be read is ``?``.
"""

from __future__ import annotations

import posixpath
import re
import shlex
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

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
_FS_FIRST: Final = frozenset(
    {
        "writeFile",
        "appendFile",
        "mkdir",
        "mkdtemp",
        "rm",
        "rmdir",
        "unlink",
        "createWriteStream",
        "truncate",
    }
)
_FS_SECOND: Final = frozenset({"rename", "copyFile", "cp", "symlink", "link"})
_RUST_ROOTS: Final = frozenset({"lib", "main", "mod"})
_TS_SUFFIXES: Final = (
    ".ts",
    ".tsx",
    ".mts",
    ".cts",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".d.ts",
)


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
    """The body of a plain string literal, or ``None`` for anything else.

    An f-string, or a template or shell string that interpolates, is not plain.
    """
    found = _STRING.match(text.strip())
    if found is None or text.lstrip().startswith(("f", "F")):
        return None
    body, quote = found.group("body"), found.group("q")
    if quote in body:
        return None
    if quote == "`" and "${" in body:
        return None
    return body


def _split_slash(text: str) -> list[str]:
    """Split a path expression on the ``/`` operators outside string literals."""
    parts: list[str] = []
    quote = ""
    current: list[str] = []
    for char in text:
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "/":
            parts.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    parts.append("".join(current).strip())
    return parts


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
    parts = [_part(p, constants) for p in _split_slash(text)]
    if not parts or any(p is None for p in parts):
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
    if not words:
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
    if language == "bash":
        return True
    return _CALLEE_SPLIT.split(callee)[-1] in sql_calls


def python_bindings(imports: Iterable[Match]) -> dict[str, str]:
    """Map each name a Python import binds to the module it names.

    ``import a.b`` binds ``a.b``; ``from a import b, c as d`` binds ``b`` to
    ``a.b`` and ``d`` to ``a.c``. ``import a.b as c`` is not resolved: the
    import rule does not capture the alias.
    """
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
    """True when ``module`` itself is a repo file or package.

    An absolute name is looked up under the importer's folder, each of
    ``roots``, ``src`` and the repo root. A relative name such as ``..pkg.x``
    is looked up from the importer's folder only, and one that climbs above
    the repo root names nothing. A folder of Python files is a package with
    or without ``__init__.py``. Every part must resolve: ``pkg.missing``
    is not a repo module because ``pkg`` is. With ``namespace`` false only a
    module file or a package with ``__init__.py`` counts, as only those hold
    attributes.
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


def python_sources(imports: Iterable[Match]) -> dict[str, str]:
    """Map each name a Python import binds to the module the import reads.

    ``import a.b`` reads ``a.b``; ``from a import b`` reads ``a``, so ``b``
    may be a submodule or an attribute of ``a``.
    """
    sources: dict[str, str] = {}
    for match in imports:
        module = match.captures.get("M", "")
        names = match.captures.get("NAMES", "")
        if not names:
            sources[module] = module
            continue
        for name in names.split(","):
            original, _, alias = name.strip().partition(" as ")
            if original and original != "*":
                sources[(alias or original).strip()] = module
    return sources


def _python_owner(obj: str, path: str, context: _FileContext) -> str | None:
    bindings = context.bindings
    head = obj
    if obj in bindings:
        owner = bindings[obj]
    else:
        head, _, rest = obj.partition(".")
        if head not in bindings or not rest:
            return None
        owner = f"{bindings[head]}.{rest}"
    bound = bindings[head]
    source = context.sources.get(head, bound)
    files, roots = context.repo_files, context.python_roots
    if python_repo_module(bound, path, files, roots):
        return owner
    if source == bound or not python_repo_module(
        source, path, files, roots, namespace=False
    ):
        return None
    return owner


def _split_top(text: str) -> list[str]:
    """Split on the commas outside braces."""
    items: list[str] = []
    depth, start = 0, 0
    for index, char in enumerate(text):
        depth += {"{": 1, "}": -1}.get(char, 0)
        if char == "," and depth == 0:
            items.append(text[start:index])
            start = index + 1
    items.append(text[start:])
    return items


def rust_uses(argument: str) -> dict[str, list[str]]:
    """Map each name a Rust ``use`` argument binds to the path it names.

    ``crate::state::{self, LEVEL as L}`` binds ``state`` to
    ``crate::state`` and ``L`` to ``crate::state::LEVEL``. A glob binds
    nothing.
    """
    bound: dict[str, list[str]] = {}

    def walk(prefix: list[str], tree: str) -> None:
        tree = tree.strip()
        if tree.endswith("}"):
            head, _, body = tree.partition("{")
            base = prefix + [p for p in head.split("::") if p.strip()]
            for item in _split_top(body[:-1]):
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
    """The Cargo package root a Rust file belongs to.

    The nearest folder above the file that holds a ``Cargo.toml`` repo file,
    else the folder before the last ``src``, else the repo root.
    """
    folder = posixpath.dirname(path)
    while folder:
        if posixpath.join(folder, "Cargo.toml") in files:
            return folder
        folder = posixpath.dirname(folder)
    if "Cargo.toml" in files:
        return ""
    parts = path.split("/")
    if "src" in parts[:-1]:
        return "/".join(parts[: len(parts) - 2 - parts[-2::-1].index("src")])
    return ""


def rust_target(path: str, files: Collection[str]) -> str:
    """The Cargo target a Rust file belongs to.

    Library and binary targets in one package are separate crates, so
    ``src/lib.rs`` and ``src/main.rs`` do not share statics. Extra binaries
    are ``src/bin/<name>.rs`` and ``src/bin/<name>/``. A package with no
    ``src/lib.rs`` treats the rest of ``src`` as the ``src/main.rs`` binary.
    ``build.rs``, examples, integration tests and benches are their own
    targets.
    """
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


def _rust_owner(obj: str, name: str, context: _FileContext) -> str | None:
    uses = context.uses
    if obj:
        segments = [*obj.split("::"), name]
    elif name in uses:
        segments = list(uses[name])
    else:
        return None
    if segments[0] in uses and len(segments) > 1:
        segments = uses[segments[0]] + segments[1:]
    segments = rust_absolute(segments, context.module)
    declared = context.rust_statics.get((context.target, "::".join(segments)))
    if declared is None or declared == context.path:
        return None
    return "::".join(segments[:-1]) or None


def attr_target(match: Match, language: str, context: _FileContext) -> str | None:
    """The module an attribute write changes, or ``None`` for a local object.

    Python and TypeScript need an import binding; Rust and C++ name the
    module or namespace in the path itself.
    """
    obj = match.captures.get(_OBJECT, "")
    attribute = match.captures.get(_ATTRIBUTE, "")
    if language == "python":
        return _python_owner(obj, match.path, context)
    if language in {"ts", "tsx"}:
        source = context.bindings.get(obj)
        if source is None:
            return None
        return _ts_module(source, match.path, context.repo_files)
    if language == "rust":
        return _rust_owner(obj, attribute, context)
    if language == "cpp":
        qualified = f"{obj}::{attribute}" if obj else attribute
        definers = context.cpp_vars.get(qualified, frozenset())
        if not definers or match.path in definers:
            return None
        return qualified.rsplit("::", 1)[0] or None
    return obj or None


@dataclass(frozen=True)
class _FileContext:
    constants: dict[str, str]
    bindings: dict[str, str]
    fs_names: dict[str, str]
    uses: dict[str, list[str]]
    module: list[str]
    path: str
    repo_files: frozenset[str]
    python_roots: tuple[str, ...]
    rust_statics: Mapping[tuple[str, str], str]
    target: str
    sources: dict[str, str]
    cpp_vars: Mapping[str, frozenset[str]]


def _rust_uses(path_matches: Sequence[Match]) -> dict[str, list[str]]:
    """A Rust file's ``use`` bindings."""
    uses: dict[str, list[str]] = {}
    for match in path_matches:
        if (rule_parts(match.rule) or ("", ""))[0] == USE:
            uses.update(rust_uses(match.captures.get("USE", "")))
    return uses


def rust_statics(
    matches: Iterable[Match], files: Collection[str] = ()
) -> dict[tuple[str, str], str]:
    """Map each Rust ``static mut`` to the file that declares it.

    The key is the static's Cargo target, as ``rust_target`` names it, and
    its qualified path, so a package's library and binary keep separate
    ``crate::state::LEVEL`` statics.
    """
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
    enclosing = [
        n for n in namespaces.get(match.path, ()) if n.start <= match.line <= n.end
    ]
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


def _context(path: str, path_matches: Sequence[Match], repo: _Repo) -> _FileContext:
    raw: dict[str, str] = {}
    imports = [m for m in path_matches if m.rule == IMPORT_PYTHON]
    bindings = python_bindings(imports)
    sources = python_sources(imports)
    fs_names: dict[str, str] = {}
    for match in path_matches:
        parts = rule_parts(match.rule)
        if parts is None:
            continue
        obj = match.captures.get(_OBJECT, "")
        if parts[0] == CONST:
            raw[match.captures.get("NAME", "")] = match.captures.get("VAL", "")
        elif parts[0] in {NSIMPORT, ALIAS}:
            bindings[obj] = match.captures.get("M", "")
            sources[obj] = bindings[obj]
        elif parts[0] == FSIMPORT:
            fs_names[obj] = match.captures.get("NAME", obj)
    return _FileContext(
        _constants(raw),
        bindings,
        fs_names,
        _rust_uses(path_matches),
        rust_module(path) if path.endswith(".rs") else [],
        path,
        repo.files,
        repo.python_roots,
        repo.rust_statics,
        rust_target(path, repo.files) if path.endswith(".rs") else "",
        sources,
        repo.cpp_vars,
    )


def _call_target(match: Match, context: _FileContext) -> str | None:
    """The path a call through a named ``fs`` import writes, or ``None``."""
    original = context.fs_names.get(match.captures.get(_CALLEE, ""), "")
    original = original.removesuffix("Sync")
    if original in _FS_FIRST:
        text = match.captures.get(_TARGET, "")
    elif original in _FS_SECOND:
        text = match.captures.get(_SECOND, "")
    else:
        return None
    return _repo_path(path_value(text, context.constants))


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
    """Every write site in ``matches``, sorted by path and line.

    ``repo_files`` lists the repo's files, so a Python attribute write counts
    only on a repo module; ``python_roots`` are the ``[graph]`` import roots.
    Each match is its own site, so two writes on one
    line count twice.
    """
    files = frozenset(repo_files)
    repo = _Repo(
        files, tuple(python_roots), rust_statics(matches, files), cpp_variables(matches)
    )
    by_path: dict[str, list[Match]] = {}
    for match in matches:
        if match.rule.startswith(WRITE_PREFIX) or match.rule == IMPORT_PYTHON:
            by_path.setdefault(match.path, []).append(match)
    sites: list[WriteSite] = []
    for path, path_matches in by_path.items():
        context = _context(path, path_matches, repo)
        for match in path_matches:
            parts = rule_parts(match.rule)
            if parts is None or parts[0] not in {*KINDS, CALL}:
                continue
            target = _target(match, parts[0], parts[1], context, sql_calls)
            if target is not None:
                kind = "fs" if parts[0] == CALL else parts[0]
                sites.append(WriteSite(path, match.line, kind, target))
    return sorted(sites)
