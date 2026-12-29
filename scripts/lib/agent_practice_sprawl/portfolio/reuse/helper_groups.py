"""Find helper functions that several repos keep rewriting.

A helper group is a set of functions in 3 or more repos that share a
normalized name (``writeJsonAtomic`` and ``write_json_atomic`` are one name),
or that one purpose rule matches (atomic write, JSON file I/O, file hash).
A name group counts plain functions only, not methods, classes or test code.
It is ``name-only`` until a purpose rule matches its members in 3 or more
repos, which makes it ``confirmed``. Purpose groups are always ``confirmed``.

Definitions and ast-grep both run on the farm folder of each repo, so they read
each repo at ``HEAD``. A repo whose tool fails is recorded as unavailable and
the scan goes on with the others.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.files import TEST_GLOBS, matches
from agent_practice_sprawl.inspect.architecture import Definition, definitions
from agent_practice_sprawl.readers.astgrep import RULES_DIR, run_astgrep
from agent_practice_sprawl.readers.tools import ToolResult

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from agent_practice_sprawl.portfolio.tools.farm import Farm
    from agent_practice_sprawl.readers.astgrep import Match

MIN_REPOS: Final = 3
HELPER_KINDS: Final = frozenset({"function", "method"})
MIN_NAME_LENGTH: Final = 4
CHUNK_FILES: Final = 500
TEST_PATHS: Final = (
    *TEST_GLOBS,
    "test/**",
    "**/test/**",
    "**/conftest.py",
    "**/*_test.rs",
)
PURPOSE_SGCONFIG: Final = RULES_DIR / "purpose" / "sgconfig.yml"
PURPOSE_PREFIX: Final = "purpose-"
PURPOSE_SUFFIXES: Final = (".py",)
_SEPARATORS: Final = re.compile(r"[_\-\s]+")

DEFAULT_IGNORE: Final = frozenset(
    {"main", "run", "load", "save", "init", "setup", "parse", "test", "get", "set"}
    | {"read", "write", "close", "update", "wrapper", "inner", "helper", "handler"}
    | {"callback", "cli", "build", "render", "format", "check", "validate"}
    | {"process", "execute", "start", "stop", "reset", "clear", "create", "delete"}
    | {"apply", "convert", "to_dict", "from_dict", "name", "value"}
)
"""Normalized names too common to say anything."""

type Label = Literal["name-only", "confirmed"]
type Where = tuple[str, str, int]
"""A repo, a repo-relative path and a 1-based line."""


@dataclass(frozen=True)
class HelperGroup:
    kind: Literal["name", "purpose"]
    key: str
    """The normalized name, or the purpose rule id."""
    label: Label
    repos: tuple[str, ...]
    members: tuple[Definition, ...]
    purposes: tuple[str, ...]
    """The purpose rules that matched a member."""


@dataclass(frozen=True)
class Unavailable:
    repo: str
    tool: str
    error: str


@dataclass(frozen=True)
class HelperScan:
    groups: list[HelperGroup]
    unavailable: list[Unavailable]


def normalize(name: str) -> str:
    """Lowercase ``name`` and drop ``_``, ``-`` and spaces.

    Camel-case words need no splitting: lowercasing joins ``readJSON`` and
    ``read_json`` as ``readjson``.
    """
    return _SEPARATORS.sub("", name).lower()


def _is_dunder(name: str) -> bool:
    return len(name) > 4 and name.startswith("__") and name.endswith("__")


def _enclosing(
    defs: Iterable[Definition], purposes: Iterable[Match]
) -> dict[Where, set[str]]:
    """Map each definition (repo, path, line) to the purpose rules that match inside it.

    A purpose match path is ``<repo>/<repo-relative path>``. The match belongs
    to the last definition in its file that starts on or before its line.
    """
    starts: dict[tuple[str, str], list[int]] = {}
    for d in defs:
        starts.setdefault((d.repo, d.path), []).append(d.line)
    for lines in starts.values():
        lines.sort()
    found: dict[Where, set[str]] = {}
    for match in purposes:
        repo, _, path = match.path.partition("/")
        lines = starts.get((repo, path), [])
        index = bisect_right(lines, match.line) - 1
        if index >= 0:
            found.setdefault((repo, path, lines[index]), set()).add(match.rule)
    return found


def _spans(members: Iterable[Definition]) -> tuple[str, ...]:
    return tuple(sorted({d.repo for d in members}))


def _is_test_code(d: Definition) -> bool:
    return matches(d.path, TEST_PATHS) or d.name.startswith("test_")


def _is_name_candidate(d: Definition, key: str, skip: set[str]) -> bool:
    return (
        d.kind == "function"
        and len(key) >= MIN_NAME_LENGTH
        and key not in skip
        and not _is_dunder(d.name)
    )


def _name_groups(
    defs: Iterable[Definition],
    rules_at: dict[Where, set[str]],
    ignore: frozenset[str],
) -> list[HelperGroup]:
    skip = {normalize(n) for n in ignore}
    by_name: dict[str, list[Definition]] = {}
    for d in defs:
        key = normalize(d.name)
        if _is_name_candidate(d, key, skip):
            by_name.setdefault(key, []).append(d)
    groups: list[HelperGroup] = []
    for key, members in by_name.items():
        repos = _spans(members)
        if len(repos) < MIN_REPOS:
            continue
        rules = _confirming_rules(members, rules_at)
        label: Label = "confirmed" if rules else "name-only"
        groups.append(
            HelperGroup("name", key, label, repos, tuple(members), tuple(rules))
        )
    return groups


def _confirming_rules(
    members: Iterable[Definition], rules_at: dict[Where, set[str]]
) -> list[str]:
    """The purpose rules that match members in 3 or more distinct repos."""
    repos: dict[str, set[str]] = {}
    for d in members:
        for rule in rules_at.get((d.repo, d.path, d.line), ()):
            repos.setdefault(rule, set()).add(d.repo)
    return sorted(r for r, found in repos.items() if len(found) >= MIN_REPOS)


def _purpose_groups(
    defs: Iterable[Definition], rules_at: dict[Where, set[str]]
) -> list[HelperGroup]:
    by_rule: dict[str, list[Definition]] = {}
    for d in defs:
        for rule in rules_at.get((d.repo, d.path, d.line), ()):
            by_rule.setdefault(rule, []).append(d)
    return [
        HelperGroup(
            "purpose", rule, "confirmed", _spans(members), tuple(members), (rule,)
        )
        for rule, members in by_rule.items()
        if len(_spans(members)) >= MIN_REPOS
    ]


def helper_groups(
    defs: list[Definition], purposes: list[Match], ignore: frozenset[str]
) -> list[HelperGroup]:
    """Group helpers by normalized name and by purpose rule; keep groups in 3+ repos.

    ``purposes`` are ``purpose-*`` matches whose ``path`` is
    ``<repo>/<repo-relative path>``. Groups come widest first.
    """
    rules_at = _enclosing(defs, purposes)
    defs = [d for d in defs if d.kind in HELPER_KINDS and not _is_test_code(d)]
    groups = _name_groups(defs, rules_at, ignore) + _purpose_groups(defs, rules_at)
    return sorted(groups, key=lambda g: (-len(g.repos), g.kind, g.key))


def _files_by_repo(farm: Farm) -> dict[str, list[str]]:
    files: dict[str, list[str]] = {}
    for repo, path in farm.index.values():
        files.setdefault(repo, []).append(path)
    return {repo: sorted(paths) for repo, paths in files.items()}


def _qualified(repo: str, matches: list[Match]) -> list[Match]:
    return [
        replace(m, path=f"{repo}/{m.path}")
        for m in matches
        if m.rule.startswith(PURPOSE_PREFIX)
    ]


def _definitions_in_chunks(
    root: Path, files: list[str], repo: str
) -> list[Definition] | ToolResult:
    """``definitions`` over ``CHUNK_FILES`` files at a time; a failed chunk fails the repo."""
    found: list[Definition] = []
    for start in range(0, len(files), CHUNK_FILES):
        chunk = definitions(root, files[start : start + CHUNK_FILES], repo)
        if isinstance(chunk, ToolResult):
            return chunk
        found.extend(chunk)
    return found


def scan_helpers(
    farm: Farm,
    dest: Path,
    ignore: frozenset[str] = DEFAULT_IGNORE,
    config: Path = PURPOSE_SGCONFIG,
) -> HelperScan:
    """Find definitions and purpose matches in each repo's farm folder, then group them.

    A failed tool leaves the repo out of that part of the result and names it
    in ``unavailable``. ``dest`` is the folder ``build_farm`` filled.
    """
    defs: list[Definition] = []
    purposes: list[Match] = []
    unavailable: list[Unavailable] = []
    for repo, files in _files_by_repo(farm).items():
        root = dest.resolve() / repo
        found = _definitions_in_chunks(root, files, repo)
        if isinstance(found, ToolResult):
            unavailable.append(Unavailable(repo, "symbols", found.error))
            continue
        defs.extend(found)
        python = [f for f in files if f.endswith(PURPOSE_SUFFIXES)]
        matched = run_astgrep(root, python, config)
        if isinstance(matched, ToolResult):
            unavailable.append(Unavailable(repo, "ast-grep", matched.error))
            continue
        purposes.extend(_qualified(repo, matched))
    return HelperScan(helper_groups(defs, purposes, ignore), unavailable)
