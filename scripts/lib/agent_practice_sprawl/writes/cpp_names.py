"""C++ variables and the namespace each one lives in."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.writes.targets import rule_parts

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from agent_practice_sprawl.readers.matches import Match
NSVAR: Final = "nsvar"
NS: Final = "ns"
OBJECT: Final = "OBJ"
ATTRIBUTE: Final = "ATTR"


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
    obj = match.captures.get(OBJECT, "")
    attr = match.captures.get(ATTRIBUTE, "")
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
