"""v2 pairs: two copies whose names match once the version markers are stripped.

The strong markers are ``_v<N>``, ``new_``, ``old_``, ``legacy_``,
``_compat``, ``_legacy``, ``_old`` and ``_new``, and their camelCase forms such
as ``StoreV2``, ``newStore``, ``LegacyClient`` and ``ClientCompat``. The weak
marker is a trailing ``2``, except after a known stem such as ``log``. A pair is live when both
sides have importers or callers outside the tests. ``pair_counts`` judges a
live pair once it is 30 days old, or when its old side gains callers; the
first-seen dates are in the baseline (``Baseline.first_seen``).
"""

from __future__ import annotations

import datetime
import re
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, Literal, NamedTuple

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.readers.functions import MODULE_SCOPE

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

    from agent_practice_sprawl.baseline import Seen
    from agent_practice_sprawl.inspect.architecture import Definition
    from agent_practice_sprawl.readers.graph import FileEdge

PAIR_AGE_DAYS: Final = 30
_OLD: Final = 0
_PLAIN: Final = 1
_NEWEST: Final = 1000
_STRONG: Final = (
    (re.compile(r"(?:_v|(?<=[a-z0-9])V)(\d+)(?=_|[A-Z]|$)"), None),
    (re.compile(r"^(?:old|legacy)_|^(?:old|legacy|Old|Legacy)(?=[A-Z])"), _OLD),
    (re.compile(r"^new_|^(?:new|New)(?=[A-Z])"), _NEWEST),
    (
        re.compile(
            r"_(?:compat|legacy|old)(?=_|$)|(?<=[a-z0-9])(?:Compat|Legacy|Old)(?=[A-Z]|$)"
        ),
        _OLD,
    ),
    (re.compile(r"_new(?=_|$)|(?<=[a-z0-9])New(?=[A-Z]|$)"), _NEWEST),
)
"""Strong version markers in order, snake_case and camelCase, each with the
rank it gives; ``None`` takes the number after ``_v`` or ``V``. A plain name
ranks 1, so ``store`` is older than ``store_v2`` and newer than ``store_old``."""
_TRAILING_TWO: Final = re.compile(r"(?<=[^\d_])2$")
API_STEMS: Final = frozenset({"log", "atan", "sha", "md", "vec", "base", "http", "utf"})
"""Stems whose trailing ``2`` is part of a known name, such as ``log2``."""

type Strength = Literal["", "weak", "strong"]


class Stripped(NamedTuple):
    """A name without its version marker. ``strength`` is ``""`` without one,
    ``weak`` for a trailing ``2`` and ``strong`` for the others."""

    base: str
    rank: int
    strength: Strength


@dataclass(frozen=True)
class VersionPair:
    """Two live copies. ``old`` and ``new`` are ``path::name`` identities;
    a file side's name is ``<module>``."""

    old: str
    new: str
    old_callers: int
    new_callers: int


def strip_markers(name: str) -> Stripped:
    """Strip the strong markers, or else a weak trailing ``2``.

    A camelCase name keeps a lower-case start, so ``newStore`` gives ``store``.
    """
    base, rank = name, _PLAIN
    found_any = False
    for pattern, given in _STRONG:
        found = pattern.search(base)
        if found is None:
            continue
        if not found_any:
            rank = int(found.group(1)) if given is None else given
        found_any = True
        base = base[: found.start()] + base[found.end() :]
    if found_any:
        lower = name[:1].islower() and base[:1].isupper()
        return Stripped(base[:1].lower() + base[1:] if lower else base, rank, "strong")
    two = _TRAILING_TWO.search(name)
    if two is not None and name[: two.start()].lower() not in API_STEMS:
        return Stripped(name[: two.start()], 2, "weak")
    return Stripped(name, _PLAIN, "")


type _Member = tuple[int, str, bool]
"""``(rank, identity, marked)`` of one name in a group."""


def _pairs_of(members: Iterable[_Member]) -> list[tuple[str, str]]:
    """Order one group's members old to new and pair marked neighbours."""
    return [
        (old, new)
        for (_r, old, old_marked), (_s, new, new_marked) in pairwise(sorted(members))
        if old_marked or new_marked
    ]


def version_pairs(
    defs: Sequence[Definition], files: Sequence[str]
) -> list[tuple[str, str]]:
    """Return ``(old, new)`` identities whose names match once markers are stripped.

    Files pair by folder, suffix and stripped stem on strong markers only, and
    give ``path::<module>``. Definitions give ``path::name``: a strong marker
    pairs within one folder, a trailing ``2`` within one file. A stripped name
    starting with ``_`` never pairs, nor do two plain names.
    """
    groups: dict[tuple[str, ...], list[_Member]] = {}

    def add(key: tuple[str, ...], ident: str, found: Stripped) -> None:
        member = (found.rank, ident, bool(found.strength))
        groups.setdefault(key, []).append(member)

    for path in files:
        posix = PurePosixPath(path)
        found = strip_markers(posix.stem)
        if found.strength != "weak":
            add(
                (str(posix.parent), posix.suffix, found.base),
                f"{path}{ID_SEP}{MODULE_SCOPE}",
                found,
            )
    for d in defs:
        found = strip_markers(d.name)
        ident = f"{d.path}{ID_SEP}{d.name}"
        if found.strength != "weak":
            add((str(PurePosixPath(d.path).parent), "def", found.base), ident, found)
        if found.strength != "strong":
            add((d.path, "def", found.base), ident, found)
    pairs = {
        pair
        for key, members in groups.items()
        if key[-1] and not key[-1].startswith("_")
        for pair in _pairs_of(members)
    }
    return sorted(pairs)


def _callers(
    ident: str,
    importers: Mapping[str, set[str]],
    mentions: Mapping[str, Mapping[str, int]],
) -> int:
    """A file side's importers; a definition's importers that name it, plus its
    own file when the name appears there more than once."""
    path, _sep, name = ident.partition(ID_SEP)
    found = importers.get(path, set())
    if name == MODULE_SCOPE:
        return len(found)
    named = mentions.get(name, {})
    own = 1 if named.get(path, 0) > 1 else 0
    return sum(1 for importer in found if named.get(importer, 0) > 0) + own


def live_pairs(
    pairs: Sequence[tuple[str, str]],
    edges: Iterable[FileEdge],
    *,
    mentions: Mapping[str, Mapping[str, int]] | None = None,
    tests: Collection[str] = (),
) -> list[VersionPair]:
    """Keep the pairs where both sides have importers or callers outside tests.

    ``mentions`` maps a definition name to the source files that mention it as
    a word and how often; without it, definitions have no callers.
    """
    importers: dict[str, set[str]] = {}
    for edge in edges:
        if edge.importer not in tests and edge.importer != edge.imported:
            importers.setdefault(edge.imported, set()).add(edge.importer)
    named = mentions or {}
    result: list[VersionPair] = []
    for old, new in pairs:
        counts = (_callers(old, importers, named), _callers(new, importers, named))
        if all(counts):
            result.append(VersionPair(old, new, *counts))
    return result


def mention_counts(
    texts: Mapping[str, str], names: Collection[str]
) -> dict[str, dict[str, int]]:
    """Count each name's whole-word occurrences per file."""
    if not names:
        return {}
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, sorted(names))) + r")\b")
    counts: dict[str, dict[str, int]] = {}
    for path, text in texts.items():
        for name, count in Counter(pattern.findall(text)).items():
            counts.setdefault(name, {})[path] = count
    return counts


def pair_counts(
    pairs: Sequence[VersionPair], seen: Mapping[str, Seen], today: datetime.date
) -> dict[str, int]:
    """Section ``arch-version-pair``: the pairs to judge, valued by old callers.

    A pair is judged once it was first seen more than 30 days ago, or when
    its old side has more callers than when it was first seen. A pair not yet
    in ``seen`` is first seen today, so it is not judged.
    """
    counts: dict[str, int] = {}
    for pair in pairs:
        first = seen.get(pair.old)
        if first is None:
            continue
        age = (today - datetime.date.fromisoformat(first.date)).days
        if age > PAIR_AGE_DAYS or pair.old_callers > first.value:
            counts[pair.old] = pair.old_callers
    return counts
