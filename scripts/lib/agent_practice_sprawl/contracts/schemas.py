"""Section ``schema-coexistence``: one data shape defined in serde, Pydantic and Zod.

A shape is what the ``rules/schemas`` rules find: a serde struct or enum, a
Pydantic model or a Zod ``z.object``, with its field names. A field renamed
with ``#[serde(rename = ...)]`` or ``Field(alias=...)`` takes the new name.
Field names are compared without case, ``_`` or ``-``, so ``rename_all``
needs no conversion. Field types are not compared.

Names are grouped after dropping a trailing ``Schema``, ``Model``, ``Dto``,
``In`` or ``Out`` and lowercasing. A group spans two or more languages. The
identity is ``<shape>: <message>`` and the value is 1. Test files are skipped.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol

from agent_practice_sprawl.files import matches as glob_matches

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from agent_practice_sprawl.readers.matches import Match

SCHEMA_COEXISTENCE: Final = "schema-coexistence"
MAX_MESSAGE: Final = 160
MIN_LANGUAGES: Final = 2
_SUFFIXES: Final = ("Schema", "Model", "Dto", "In", "Out")
_LANGUAGES: Final = {"rust": "rust", "python": "python", "ts": "ts", "tsx": "ts"}
_DEFINES: Final = frozenset({"type", "model", "zod"})
_RENAMES: Final = frozenset({"rename", "alias"})


class SchemaSource(Protocol):
    """The fields of a ``config.SchemaSource`` this module reads."""

    @property
    def shape(self) -> str: ...
    @property
    def source(self) -> str: ...
    @property
    def generated(self) -> tuple[str, ...]: ...
    @property
    def hand_kept(self) -> tuple[str, ...]: ...


@dataclass(frozen=True)
class Shape:
    """One definition: its name, language, file and serialized field names."""

    name: str
    language: str
    path: str
    fields: tuple[str, ...]


def normalize(name: str) -> str:
    """The group key: ``name`` without its trailing suffixes, lowercased."""
    stripped = True
    while stripped:
        stripped = False
        for suffix in _SUFFIXES:
            if name.endswith(suffix) and len(name) > len(suffix):
                name, stripped = name[: -len(suffix)], True
    return name.lower()


def _field_key(name: str) -> str:
    return name.lower().replace("_", "").replace("-", "")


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


def _differ(source: Sequence[Shape], copy: Shape) -> str | None:
    want = {_field_key(f): f for shape in source for f in shape.fields}
    have = {_field_key(f): f for f in copy.fields}
    missing = sorted(want[k] for k in want.keys() - have.keys())
    extra = sorted(have[k] for k in have.keys() - want.keys())
    if not missing and not extra:
        return None
    text = f"fields differ: {', '.join(missing) or 'none'} / {', '.join(extra) or 'none'}"  # fmt: skip
    return text[:MAX_MESSAGE]


def _copy_message(entry: SchemaSource, group: Sequence[Shape], copy: Shape) -> str | None:  # fmt: skip
    if copy.language == entry.source or glob_matches(copy.path, entry.generated):
        return None
    if copy.language not in entry.hand_kept:
        return f"{copy.language} copy at {copy.path} is not declared"
    source = [shape for shape in group if shape.language == entry.source]
    return _differ(source, copy) if source else None


def coexistence(found: Sequence[Shape], sources: Sequence[SchemaSource]) -> dict[str, int]:  # fmt: skip
    """Findings for each shape defined in two or more languages."""
    groups: dict[str, list[Shape]] = defaultdict(list)
    for shape in found:
        groups[normalize(shape.name)].append(shape)
    declared = {entry.shape: entry for entry in sources}
    counts: dict[str, int] = {}
    for key, group in groups.items():
        languages = sorted({shape.language for shape in group})
        if len(languages) < MIN_LANGUAGES:
            continue
        entry = declared.get(key)
        if entry is None:
            counts[f"{key}: defined in {', '.join(languages)}; name one source"] = 1
            continue
        for shape in group:
            message = _copy_message(entry, group, shape)
            if message is not None:
                counts[f"{key}: {message}"] = 1
    return dict(sorted(counts.items()))
