"""Resolve file, environment, SQL and attribute writes from the shared scan.

``rules/writes`` supplies raw candidates and helper matches. File paths come
from literals, literal-only Path expressions or module constants. Environment
targets are variable names. SQL targets are lowercased table names and count
only for the configured SQL callees. Unreadable targets are ``?``.

Python attribute writes need a binding to a repo module or package, TypeScript
ones a relative namespace import. A TypeScript filesystem write counts when its
receiver is Node's fs under any name, or a conventional name never declared. A Rust
``fs::`` call counts unless ``fs`` is surely the repo's own module. Rust attribute
writes need a cross-file static in the same Cargo target, C++ writes a variable
that another file defines.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.writes.attributes import attr_target, rust_owner
from agent_practice_sprawl.writes.cpp_names import ATTRIBUTE, OBJECT, cpp_variables
from agent_practice_sprawl.writes.file_context import (
    IMPORT_PYTHON,
    FileContext,
    RepoNames,
    context_of,
    rust_statics,
)
from agent_practice_sprawl.writes.fs_calls import imported_fs_name, is_fs_write
from agent_practice_sprawl.writes.own_fs import is_own_fs
from agent_practice_sprawl.writes.targets import (
    TARGET,
    WRITE_PREFIX,
    env_target,
    fs_target,
    is_sql_call,
    path_value,
    repo_path,
    rule_parts,
    sql_table,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from agent_practice_sprawl.readers.matches import Match
KINDS: Final[tuple[str, ...]] = ("fs", "env", "sql", "attr")
CALL: Final = "call"
_CALLEE: Final = "F"
_SECOND: Final = "U"
_FS_1: Final = "writeFile|appendFile|mkdir|mkdtemp|rm|rmdir|unlink|createWriteStream"
_FS_FIRST: Final = re.compile(f"{_FS_1}|truncate")
_FS_SECOND: Final = frozenset({"rename", "copyFile", "cp", "symlink", "link"})


@dataclass(frozen=True, order=True)
class WriteSite:
    """One write: its file, 1-based line, kind and target, or ``?`` for the target.

    ``defined`` is the file that declares a Rust static, whose target is a module
    path that names no file.
    """

    path: str
    line: int
    kind: str
    target: str
    defined: str = field(default="", compare=False)


def _call_target(match: Match, context: FileContext) -> str | None:
    """The path a call through a named ``fs`` import writes, or ``None``."""
    callee = match.captures.get(_CALLEE, "")
    imported = imported_fs_name(context.lexical, match.byte_range, callee)
    if imported is None:
        return None
    first = _FS_FIRST.fullmatch(original := imported.removesuffix("Sync"))
    if first is None and original not in _FS_SECOND:
        return None
    text = match.captures.get(TARGET if first else _SECOND, "")
    return repo_path(path_value(text, context.constants))


def _target(
    match: Match,
    kind: str,
    language: str,
    context: FileContext,
    sql_calls: Collection[str],
) -> str | None:
    """A site's target, ``?`` when unreadable, ``None`` when the match is no site."""
    if kind == CALL:
        return _call_target(match, context)
    if kind == "fs":
        repo = context.repo
        if language == "rust" and is_own_fs(match, repo.by_path, repo.files):
            return None
        if language in {"ts", "tsx"} and not is_fs_write(match, context.lexical):
            return None
        return fs_target(match, language, context.constants)
    if kind == "env":
        return env_target(match, context.constants)
    if kind == "sql":
        if not is_sql_call(match.captures.get(_CALLEE, ""), sql_calls, language):
            return None
        return sql_table(match.captures.get(TARGET, ""))
    return attr_target(match, language, context)


def _resolved(
    match: Match,
    kind: str,
    language: str,
    context: FileContext,
    sql_calls: Collection[str],
) -> tuple[str, str] | None:
    """A site's target and, for a Rust static, the file that declares it."""
    if kind == "attr" and language == "rust":
        obj = match.captures.get(OBJECT, "")
        return rust_owner(match, obj, match.captures.get(ATTRIBUTE, ""), context)
    target = _target(match, kind, language, context, sql_calls)
    return None if target is None else (target, "")


def write_sites(
    matches: Sequence[Match],
    sql_calls: Collection[str],
    repo_files: Iterable[str],
    python_roots: Iterable[str] = (),
) -> list[WriteSite]:
    """Return one site per match, including repeated writes on the same line."""
    files = frozenset(repo_files)
    statics, cpp = rust_statics(matches, files), cpp_variables(matches)
    by_path: dict[str, list[Match]] = {}
    for match in sorted(
        filter(
            lambda m: m.rule.startswith(WRITE_PREFIX) or m.rule == IMPORT_PYTHON,
            matches,
        ),
        key=lambda m: (m.path, m.byte_range or (), repr(m)),
    ):
        by_path.setdefault(match.path, []).append(match)
    repo = RepoNames(files, tuple(python_roots), statics, cpp, by_path)
    sites: list[WriteSite] = []
    for path, path_matches in by_path.items():
        context = None
        for match in path_matches:
            parts = rule_parts(match.rule)
            if parts is None or parts[0] not in {*KINDS, CALL}:
                continue
            if context is None:
                context = context_of(path, path_matches, repo)
            found = _resolved(match, parts[0], parts[1], context, sql_calls)
            if found is not None:
                kind = "fs" if parts[0] == CALL else parts[0]
                sites.append(WriteSite(path, match.line, kind, *found))
    return sorted(sites)
