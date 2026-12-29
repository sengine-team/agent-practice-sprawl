"""The data shapes the ``schema-`` rules find in Rust, Python and TypeScript."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from agent_practice_sprawl.readers.matches import Match
_LANGUAGES: Final = {"rust": "rust", "python": "python", "ts": "ts", "tsx": "ts"}
_DEFINES: Final = frozenset({"type", "model", "zod"})
_RENAMES: Final = frozenset({"rename", "alias"})


@dataclass(frozen=True)
class Shape:
    """One definition: its name, language, file and serialized field names."""

    name: str
    language: str
    path: str
    fields: tuple[str, ...]


def _unquote(text: str) -> str:
    return text.strip("\"'`")


def _schema_rule(match: Match) -> tuple[str, str] | None:
    """The language and kind a ``schema-<language>-<kind>`` rule names."""
    parts = match.rule.split("-")
    if parts[0] != "schema" or len(parts) < 3:
        return None
    lang = _LANGUAGES.get(parts[1])
    return None if lang is None else (lang, parts[2])


def _new_name(match: Match) -> str:
    alias = match.captures.get("ALIAS")
    if alias is None:
        return _renamed(match.captures.get("ATTR", ""))
    return _unquote(alias)


def shapes(matches: Iterable[Match], skip: Collection[str]) -> list[Shape]:
    """Every shape the ``schema-`` rules found outside ``skip``."""
    language: dict[tuple[str, str], str] = {}
    fields: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    renamed: dict[tuple[str, str, str], str] = {}
    for match in matches:
        if match.path in skip or (rule := _schema_rule(match)) is None:
            continue
        lang, kind = rule
        owner = (match.path, match.captures.get("NAME", ""))
        field = _unquote(match.captures.get("FIELD", ""))
        if kind in _DEFINES:
            language[owner] = lang
        elif kind == "field":
            fields[owner][field] = field
        elif kind in _RENAMES:
            renamed[(*owner, field)] = _new_name(match)
    for (path, name, field), new in renamed.items():
        if new and field in fields[(path, name)]:
            fields[(path, name)][field] = new
    return [
        Shape(name, lang, path, tuple(fields[(path, name)].values()))
        for (path, name), lang in sorted(language.items())
    ]


def _renamed(text: str) -> str:
    """The new name in ``"x"`` or in ``#[serde(rename = "x")]``."""
    _head, sep, tail = text.partition("rename")
    if sep:
        text = tail.partition("=")[2].strip().split(",")[0].split(")")[0]
    return _unquote(text.strip())
