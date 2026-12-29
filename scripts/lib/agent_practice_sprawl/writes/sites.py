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
    from collections.abc import Collection, Iterable, Iterator, Sequence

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


def _is_write(
    match: Match,
    kind: str,
    language: str,
    context: FileContext,
    sql_calls: Collection[str],
) -> bool:
    """Whether the call a file or SQL rule found is one, by what its names are bound to."""
    if kind == "sql":
        return is_sql_call(match.captures.get(_CALLEE, ""), sql_calls, language)
    if kind == "fs" and language == "rust":
        return not is_own_fs(match, context.repo.by_path, context.repo.files)
    if kind == "fs" and language in {"ts", "tsx"}:
        return is_fs_write(match, context.lexical)
    return True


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
    if not _is_write(match, kind, language, context, sql_calls):
        return None
    if kind == "fs":
        return fs_target(match, language, context.constants)
    if kind == "env":
        return env_target(match, context.constants)
    if kind == "sql":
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


def _by_path(matches: Iterable[Match]) -> dict[str, list[Match]]:
    """The write and Python import matches of each file, in source order."""
    wanted = [m for m in matches if m.rule.startswith(WRITE_PREFIX) or m.rule == IMPORT_PYTHON]  # fmt: skip
    by_path: dict[str, list[Match]] = {}
    for match in sorted(wanted, key=lambda m: (m.path, m.byte_range or (), repr(m))):
        by_path.setdefault(match.path, []).append(match)
    return by_path


def _file_sites(
    path: str, repo: RepoNames, sql_calls: Collection[str]
) -> Iterator[WriteSite]:
    matches = repo.by_path[path]
    rules = [(match, rule_parts(match.rule)) for match in matches]
    writes = [(m, *parts) for m, parts in rules if parts and parts[0] in {*KINDS, CALL}]
    if not writes:
        return
    context = context_of(path, matches, repo)
    for match, kind, language in writes:
        found = _resolved(match, kind, language, context, sql_calls)
        if found is not None:
            yield WriteSite(path, match.line, "fs" if kind == CALL else kind, *found)


def write_sites(
    matches: Sequence[Match],
    sql_calls: Collection[str],
    repo_files: Iterable[str],
    python_roots: Iterable[str] = (),
) -> list[WriteSite]:
    """Return one site per match, including repeated writes on the same line."""
    files = frozenset(repo_files)
    statics, cpp = rust_statics(matches, files), cpp_variables(matches)
    by_path = _by_path(matches)
    repo = RepoNames(files, tuple(python_roots), statics, cpp, by_path)
    return sorted(
        site for path in by_path for site in _file_sites(path, repo, sql_calls)
    )
