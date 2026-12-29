"""Read what a write names: a path, an environment variable or an SQL table."""

from __future__ import annotations

import posixpath
import re
import shlex
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from agent_practice_sprawl.readers.matches import Match

WRITE_PREFIX: Final = "write-"
UNRESOLVED: Final = "?"

TARGET: Final = "T"
_NAME: Final = "N"
_COMMAND: Final = "CMD"
# Commands whose last argument is the path they write; the rest write their first.
_LAST_ARGUMENT: Final = frozenset({"mv", "cp", "ln", "install"})
_STRING: Final = re.compile(
    r"""^(?:[rRbBuU]{0,2}|r\#*)(?P<q>'''|\"\"\"|'|"|`)(?P<body>.*)(?P=q)\#*$""",
    re.DOTALL,
)
_PATH_CALL: Final = re.compile(
    r"^(?:pathlib\.)?(?:Pure)?Path\((?P<arg>.*)\)$|^(?:std::path::)?Path(?:Buf)?::new\((?P<rarg>.*)\)$",
    re.DOTALL,
)
# A slash outside string literals: the text after it holds only closed quotes.
_SLASH: Final = re.compile(r"""/(?=(?:[^'"]|'[^']*'|"[^"]*")*\Z)""")
_IDENTIFIER: Final = re.compile(r"^[A-Za-z_]\w*$")
_SHELL_UNSAFE: Final = re.compile(r"[$`*?\[]")
_SQL_TABLE: Final = re.compile(
    r"""\b(?:insert\s+(?:or\s+\w+\s+)?into|replace\s+into|update(?:\s+or\s+\w+)?|delete\s+from"""
    r"""|(?:create|drop|alter)\s+(?:(?:temp|temporary|virtual)\s+)?(?:table|view)"""
    r"""(?:\s+if\s+(?:not\s+)?exists)?)\s+[`"\[]?(?P<table>[\w.]+)""",
    re.IGNORECASE | re.DOTALL,
)
_CALLEE_SPLIT: Final = re.compile(r"\.|::|->")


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


def repo_path(path: str | None) -> str:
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
    return repo_path(_shell_word(target))


def fs_target(match: Match, language: str, constants: Mapping[str, str]) -> str:
    """The repo-relative path a file write names, or ``?``."""
    if _COMMAND in match.captures:
        return _command_target(match.captures[_COMMAND])
    text = match.captures.get(TARGET, "")
    if language == "bash":
        return repo_path(_shell_word(text))
    return repo_path(path_value(text, constants))


def env_target(match: Match, constants: Mapping[str, str]) -> str:
    """The environment variable a write names, or ``?``."""
    name = match.captures.get(_NAME)
    if name:
        return name
    text = match.captures.get(TARGET, "")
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
