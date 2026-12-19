"""Write sites: the ``write-*`` matches of the shared scan, each with a kind and a target.

``rules/writes`` matches file, environment, SQL and attribute writes in Python,
TypeScript, Rust, C++ and Bash. Each rule id is ``write-<kind>-<language>``.
Helper rules give no site: ``write-const-*`` records a module constant bound
to a literal, ``write-nsimport-*`` a TypeScript namespace import,
``write-fsimport-*`` a TypeScript named import from ``fs``, ``write-alias-*``
a Python ``import a as b``, and ``write-nsvar-*`` a C++ namespace variable
this file defines. A target is read only from literals, never by data flow:

- ``fs``: a string literal, a ``Path`` built from literals, or a module
  constant holding one, relative to the repo root.
- ``env``: the variable name.
- ``sql``: the table the statement writes, lowercased. Only callees whose last
  name is in ``[writes] sql_calls`` count.
- ``attr``: the module that defines the attribute, as imported. An attribute
  write on a name no import binds is a local object and gives no site, and so
  is one on a standard-library module, a Rust ``self::`` path or a C++
  namespace variable defined in the same file.

A TypeScript file write through a bare callee, such as ``rename(a, b)``, is a
site only when a named ``fs`` import binds that name.

A target that cannot be read is ``?``.
"""

from __future__ import annotations

import posixpath
import re
import shlex
import sys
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


def _python_owner(obj: str, bindings: Mapping[str, str]) -> str | None:
    if obj in bindings:
        owner = bindings[obj]
    else:
        head, _, rest = obj.partition(".")
        if head not in bindings or not rest:
            return None
        owner = f"{bindings[head]}.{rest}"
    if owner.partition(".")[0] in sys.stdlib_module_names:
        return None
    return owner


def attr_target(
    match: Match,
    language: str,
    bindings: Mapping[str, str],
    local_vars: Collection[str] = (),
) -> str | None:
    """The module an attribute write changes, or ``None`` for a local object.

    Python and TypeScript need an import binding; Rust and C++ name the
    module or namespace in the path itself. ``local_vars`` holds the C++
    ``namespace::variable`` names this file defines.
    """
    obj = match.captures.get(_OBJECT, "")
    if language == "python":
        return _python_owner(obj, bindings)
    if language in {"ts", "tsx"}:
        source = bindings.get(obj)
        if source is None:
            return None
        return posixpath.normpath(posixpath.join(posixpath.dirname(match.path), source))
    if (
        language == "cpp"
        and f"{obj}::{match.captures.get(_ATTRIBUTE, '')}" in local_vars
    ):
        return None
    return obj or None


@dataclass(frozen=True)
class _FileContext:
    constants: dict[str, str]
    bindings: dict[str, str]
    fs_names: frozenset[str]
    local_vars: frozenset[str]


def _context(path_matches: Sequence[Match]) -> _FileContext:
    raw: dict[str, str] = {}
    bindings = python_bindings(m for m in path_matches if m.rule == IMPORT_PYTHON)
    fs_names: set[str] = set()
    local_vars: set[str] = set()
    for match in path_matches:
        parts = rule_parts(match.rule)
        if parts is None:
            continue
        obj = match.captures.get(_OBJECT, "")
        if parts[0] == CONST:
            raw[match.captures.get("NAME", "")] = match.captures.get("VAL", "")
        elif parts[0] in {NSIMPORT, ALIAS}:
            bindings[obj] = match.captures.get("M", "")
        elif parts[0] == FSIMPORT:
            fs_names.add(obj)
        elif parts[0] == NSVAR:
            local_vars.add(f"{obj}::{match.captures.get(_ATTRIBUTE, '')}")
    literals = {n: string_literal(v) for n, v in raw.items()}
    plain = {n: v for n, v in literals.items() if v is not None}
    constants = {n: path_value(v, plain) for n, v in raw.items()}
    return _FileContext(
        {n: v for n, v in constants.items() if v is not None},
        bindings,
        frozenset(fs_names),
        frozenset(local_vars),
    )


def _target(
    match: Match,
    kind: str,
    language: str,
    context: _FileContext,
    sql_calls: Collection[str],
) -> str | None:
    """A site's target, ``?`` when unreadable, ``None`` when the match is no site."""
    if kind == "fs":
        callee = match.captures.get(_CALLEE, "")
        if (
            language in {"ts", "tsx"}
            and _IDENTIFIER.match(callee)
            and callee not in context.fs_names
        ):
            return None
        return fs_target(match, language, context.constants)
    if kind == "env":
        return env_target(match, context.constants)
    if kind == "sql":
        if not is_sql_call(match.captures.get(_CALLEE, ""), sql_calls, language):
            return None
        return sql_table(match.captures.get(_TARGET, ""))
    return attr_target(match, language, context.bindings, context.local_vars)


def write_sites(
    matches: Sequence[Match], sql_calls: Collection[str]
) -> list[WriteSite]:
    """Every write site in ``matches``, sorted by path and line.

    Each match is its own site, so two writes on one line count twice.
    """
    by_path: dict[str, list[Match]] = {}
    for match in matches:
        if match.rule.startswith(WRITE_PREFIX) or match.rule == IMPORT_PYTHON:
            by_path.setdefault(match.path, []).append(match)
    sites: list[WriteSite] = []
    for path, path_matches in by_path.items():
        context = _context(path_matches)
        for match in path_matches:
            parts = rule_parts(match.rule)
            if parts is None or parts[0] not in KINDS:
                continue
            target = _target(match, parts[0], parts[1], context, sql_calls)
            if target is not None:
                sites.append(WriteSite(path, match.line, parts[0], target))
    return sorted(sites)
