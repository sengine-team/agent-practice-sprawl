"""Abstractions with exactly one implementation outside tests.

An abstraction is a Python ``Protocol`` or ``ABC`` class, a TypeScript
``interface``, a Rust ``trait`` or a C++ class with a pure virtual function.
The ``arch-abstract-*`` rules find them and the ``arch-implements-*`` rules
find the classes and impl blocks that could implement one. Implementers are
matched to abstractions by name within one language, so only explicit
subclassing, ``implements`` and ``impl Trait for`` count. A Protocol that is
only satisfied structurally has no implementer here.

Rules for the count:

- Files under the ``tests`` globs hold neither abstractions nor implementers,
  because test doubles implement an interface on purpose.
- A class that is itself an abstraction does not implement another one, so an
  extended Protocol does not count as an implementation.
- Two abstractions with the same name in one language cannot be told apart
  by name, so neither is reported.
- An abstraction with no implementer is not reported; it is dead code.
- ``[architecture] seams`` lists ``path::Name`` abstractions that may have
  one implementer.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.files import matches as glob_matches

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Sequence

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.matches import Match

ABSTRACT_PREFIX: Final = "arch-abstract-"
IMPLEMENTS_PREFIX: Final = "arch-implements-"
_GENERICS: Final = re.compile(r"<[^<>]*>|\[[^\[\]]*\]")
_ACCESS: Final = frozenset({"public", "private", "protected", "virtual"})
_HERITAGE_IMPLEMENTS: Final = re.compile(r"\bimplements\b(.*)$", re.DOTALL)


def _group(rule: str, prefix: str) -> str:
    """The language group of a rule id; ``tsx`` is read as ``ts``."""
    language = rule.removeprefix(prefix)
    return "ts" if language == "tsx" else language


def strip_generics(text: str) -> str:
    """Remove every ``<...>`` and ``[...]`` group, innermost first."""
    previous = None
    while previous != text:
        previous = text
        text = _GENERICS.sub("", text)
    return text


def _plain_names(text: str) -> list[str]:
    """Comma-separated type names without generics, as their last dotted or ``::`` part."""
    names: list[str] = []
    for part in strip_generics(text).split(","):
        words = [w for w in part.split() if w not in _ACCESS]
        if not words or "=" in part:
            continue
        names.append(re.split(r"[.:]+", words[-1])[-1].strip("()"))
    return [n for n in names if n]


def _python_bases(match: Match) -> list[str]:
    return _plain_names(match.captures.get("BASES", "").strip("()"))


def _ts_bases(match: Match) -> list[str]:
    found = _HERITAGE_IMPLEMENTS.search(match.captures.get("HERITAGE", ""))
    return _plain_names(found.group(1)) if found else []


def _rust_bases(match: Match) -> list[str]:
    return _plain_names(match.captures.get("TRAIT", ""))


def _cpp_bases(match: Match) -> list[str]:
    return _plain_names(match.captures.get("BASES", "").lstrip(": "))


_BASES: Final[dict[str, Callable[[Match], list[str]]]] = {
    "python": _python_bases,
    "ts": _ts_bases,
    "rust": _rust_bases,
    "cpp": _cpp_bases,
}


def _declared(
    matches: Sequence[Match], tests: Sequence[str]
) -> dict[tuple[str, str], set[str]]:
    """Abstractions outside tests: (language, name) -> the files declaring it."""
    found: dict[tuple[str, str], set[str]] = defaultdict(set)
    for m in matches:
        if m.rule.startswith(ABSTRACT_PREFIX) and not glob_matches(m.path, tests):
            found[_group(m.rule, ABSTRACT_PREFIX), m.captures["NAME"]].add(m.path)
    return found


def _implementers(
    matches: Sequence[Match], tests: Sequence[str], abstract: Collection[str]
) -> dict[tuple[str, str], set[tuple[str, str]]]:
    """Implementers outside tests: (language, base name) -> {(file, class name)}."""
    found: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
    for m in matches:
        if not m.rule.startswith(IMPLEMENTS_PREFIX) or glob_matches(m.path, tests):
            continue
        language = _group(m.rule, IMPLEMENTS_PREFIX)
        name = next(iter(_plain_names(m.captures["NAME"])), "")
        if f"{m.path}{ID_SEP}{name}" in abstract:
            continue
        for base in _BASES[language](m):
            found[language, base].add((m.path, name))
    return found


def single_impl(matches: Sequence[Match], cfg: Config) -> list[str]:
    """Return ``path::Name`` of each abstraction with exactly one implementer.

    The abstractions in ``[architecture] seams`` are left out. The result is
    sorted.
    """
    tests = cfg.tests
    declared = _declared(matches, tests)
    every = {
        f"{path}{ID_SEP}{name}"
        for (_lang, name), paths in declared.items()
        for path in paths
    }
    users = _implementers(matches, tests, every)
    seams = set(cfg.architecture.seams)
    result: list[str] = []
    for (language, name), paths in declared.items():
        if len(paths) != 1 or len(users.get((language, name), ())) != 1:
            continue
        ident = f"{next(iter(paths))}{ID_SEP}{name}"
        if ident not in seams:
            result.append(ident)
    return sorted(result)
