"""One smell, read from its catalogue entry."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from agent_practice_sprawl.config import SmellSeverity
SmellKind = Literal["comment", "naming", "test", "code", "function"]
KINDS: Final[tuple[SmellKind, ...]] = ("comment", "naming", "test", "code", "function")
NOT_IN_TESTS: Final[frozenset[SmellKind]] = frozenset({"comment", "naming"})
"""Kinds whose places in test files and test code never count (ruling 1b-D)."""
ONLY_IN_TESTS: Final[frozenset[SmellKind]] = frozenset({"test"})
"""Kinds whose places count only in test files and test code."""
REQUIRED_KEYS: Final[tuple[str, ...]] = (
    "id",
    "kind",
    "title",
    "source",
    "tool",
    "rule",
    "languages",
    "severity",
    "suggested",
    "fix",
)


@dataclass(frozen=True)
class SmellSource:
    """One tool's rules that find a smell, for the languages it covers."""

    tool: str
    rules: tuple[str, ...]
    languages: frozenset[str]


@dataclass(frozen=True)
class Smell:
    id: str
    kind: SmellKind
    tool: str
    rule: str
    languages: frozenset[str]
    threshold: int | None
    severity: SmellSeverity
    fix: str
    sources: tuple[SmellSource, ...]
    in_tests: bool
    """Whether places in test files and test code count. False for comment and
    naming smells, and for a code or function smell whose catalogue entry sets
    ``in_tests = false``, such as placeholder (decision 16)."""


def _severity(value: object, where: str) -> SmellSeverity:
    for allowed in ("fail", "warn", "off"):
        if value == allowed:
            return allowed
    raise ConfigError(f"{where}: severity must be fail, warn or off, got {value!r}")


def _kind(value: object, where: str) -> SmellKind:
    for allowed in KINDS:
        if value == allowed:
            return allowed
    raise ConfigError(f"{where}: kind must be one of {', '.join(KINDS)}, got {value!r}")


def _in_tests(value: object, kind: SmellKind, where: str) -> bool:
    """Read the optional ``in_tests`` field; only ``false`` on a code or function
    smell changes anything, so any other setting is a ``ConfigError``."""
    if value is None:
        return kind not in NOT_IN_TESTS
    if value is not False:
        raise ConfigError(f"{where}: in_tests may only be false, got {value!r}")
    if kind in NOT_IN_TESTS or kind in ONLY_IN_TESTS:
        raise ConfigError(f"{where}: in_tests is fixed by kind {kind}")
    return False


def _source(item: object, where: str) -> SmellSource:
    if not is_object(item):
        raise ConfigError(f"{where}: each [[smell.sources]] must be a table")
    tool = item.get("tool")
    rules = item.get("rules")
    languages = item.get("languages")
    if (
        not isinstance(tool, str)
        or not is_list(rules)
        or not rules
        or not is_list(languages)
    ):
        raise ConfigError(
            f"{where}: a source needs a tool, a non-empty rules list and languages"
        )
    return SmellSource(
        tool=tool,
        rules=tuple(str(rule) for rule in rules),
        languages=frozenset(str(name) for name in languages),
    )


def _entry_texts(
    table: Mapping[str, object], path: Path, smell_id: str
) -> dict[str, str]:
    """The tool, rule and fix of one entry, each checked to be a string."""
    texts: dict[str, str] = {}
    for key in ("tool", "rule", "fix"):
        text = table[key]
        if not isinstance(text, str):
            raise ConfigError(f"{path}: {smell_id}: {key} must be a string")
        texts[key] = text
    return texts


def _entry_sources(
    table: Mapping[str, object], path: Path, smell_id: str, texts: Mapping[str, str]
) -> tuple[SmellSource, ...]:
    """The sources of one entry; its primary tool and rule must be among them."""
    raw_sources = table.get("sources")
    if not is_list(raw_sources) or not raw_sources:
        raise ConfigError(f"{path}: {smell_id}: needs at least one [[smell.sources]]")
    sources = tuple(_source(raw, f"{path}: {smell_id}") for raw in raw_sources)
    tool, rule = texts["tool"], texts["rule"]
    if not any(src.tool == tool and rule in src.rules for src in sources):
        raise ConfigError(
            f"{path}: {smell_id}: primary {tool} {rule} is not in its sources"
        )
    return sources


def catalogue_entry(item: object, path: Path) -> Smell:
    if not is_object(item):
        raise ConfigError(f"{path}: each [[smell]] must be a table")
    table = item
    missing = [key for key in REQUIRED_KEYS if key not in table]
    if missing:
        raise ConfigError(f"{path}: smell is missing {', '.join(missing)}")
    smell_id = table["id"]
    languages = table["languages"]
    threshold = table.get("threshold")
    if not isinstance(smell_id, str) or not is_list(languages):
        raise ConfigError(f"{path}: smell id must be a string, languages a list")
    if threshold is not None and (
        isinstance(threshold, bool) or not isinstance(threshold, int)
    ):
        raise ConfigError(f"{path}: {smell_id}: threshold must be an integer")
    texts = _entry_texts(table, path, smell_id)
    sources = _entry_sources(table, path, smell_id, texts)
    kind = _kind(table["kind"], f"{path}: {smell_id}")
    return Smell(
        id=smell_id,
        kind=kind,
        tool=texts["tool"],
        rule=texts["rule"],
        languages=frozenset(str(name) for name in languages),
        threshold=threshold,
        severity=_severity(table["severity"], f"{path}: {smell_id}"),
        fix=texts["fix"],
        sources=sources,
        in_tests=_in_tests(table.get("in_tests"), kind, f"{path}: {smell_id}"),
    )
