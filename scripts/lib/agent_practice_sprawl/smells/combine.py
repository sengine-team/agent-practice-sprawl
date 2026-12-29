"""Combine what the smell producers counted into one section per smell.

Four sources produce smells. Each stores its counts in
``SharedInputs.smells[<its name>]`` and owns no section:

- ``smells-python`` (fast): ruff, pydoclint and complexipy.
- ``smells-astgrep`` (fast): the shared ast-grep scan's ``smell-`` matches.
- ``smells-functions`` (fast): too-many-parameters, deep-nesting and
  file-complexity from lizard's metrics.
- ``smells-ts`` (full): ESLint.

Several producers feed one smell, such as todo-without-owner (ruff for
Python, ast-grep for the other languages). Two sources never write one
section: after every source has run, ``measure`` calls ``combine_smells``,
and the combined sections belong to ``smells`` alone.

- ``smell-<id>`` sums the fast producers' counts per identity. It is judged
  only when every fast producer of that smell ran and succeeded; otherwise it
  is left out, so its baseline entries stay as they are and are never read as
  fixed.
- ``smell-<id>-full`` holds ESLint's places and is judged only in a full run
  where ESLint succeeded. So ``smell-<id>`` has the same value in fast and full
  runs, and a fast run keeps the full-only entries, as it does
  ``module-cochange``.

A smell that is ``off`` gets no section. Summing never counts one place twice:
for every smell, the tools of different producers cover different languages,
so their places are in different files (``test_smell_catalogue`` checks it).
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.smells.catalogue import FULL_SUFFIX, SECTION_PREFIX

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from agent_practice_sprawl.baseline import Counts
    from agent_practice_sprawl.smells.catalogue import Smell

PYTHON_SOURCE: Final = "smells-python"
ASTGREP_SOURCE: Final = "smells-astgrep"
FUNCTIONS_SOURCE: Final = "smells-functions"
TS_SOURCE: Final = "smells-ts"
PRODUCERS: Final = frozenset(
    {PYTHON_SOURCE, ASTGREP_SOURCE, FUNCTIONS_SOURCE, TS_SOURCE}
)
COMBINED: Final = "smells"
"""The name the combined smell sections are listed under in
``Measurement.sections_by_source``."""
PRODUCER_OF_TOOL: Final[dict[str, str]] = {
    "ruff": PYTHON_SOURCE,
    "pydoclint": PYTHON_SOURCE,
    "complexipy": PYTHON_SOURCE,
    "ast-grep": ASTGREP_SOURCE,
    "lizard": FUNCTIONS_SOURCE,
    "eslint": TS_SOURCE,
}
FULL_PRODUCERS: Final = frozenset({TS_SOURCE})
PRESENT_KEY: Final = "all_ids:smells"
"""Extra key. Every place a smell identity can name this run: ``<path>::<module>``
for each listed source and test file, and ``<path>::<function>`` for each
function lizard found, without the ``#2`` overload suffix. ``follow_moves``
carries a smell entry to another file only when its own name is not here
(Ruling 1b-X). It follows the ``all_ids:<section>`` naming but covers every
smell section, so it is left out of the JSON measurement."""


def producers_of(smell: Smell) -> tuple[frozenset[str], frozenset[str]]:
    """Return the fast and the full producers of ``smell``'s tools."""
    names = {
        PRODUCER_OF_TOOL[s.tool] for s in smell.sources if s.tool in PRODUCER_OF_TOOL
    }
    return frozenset(names - FULL_PRODUCERS), frozenset(names & FULL_PRODUCERS)


def _summed(
    section: str, producers: Collection[str], produced: Mapping[str, Counts]
) -> dict[str, int] | None:
    """Sum ``section`` over ``producers``; ``None`` when none of them made it."""
    found = [produced[p][section] for p in producers if section in produced.get(p, {})]
    if not found:
        return None
    total: dict[str, int] = defaultdict(int)
    for ids in found:
        for ident, count in ids.items():
            total[ident] += count
    return dict(total)


def combine_smells(
    cat: Mapping[str, Smell], produced: Mapping[str, Counts], ok: Collection[str]
) -> Counts:
    """Return the judged smell sections from the producers' counts.

    ``produced`` maps a producer's name to its ``smell-<id>`` counts. ``ok``
    names the producers that ran and succeeded this run. A section appears
    only when every producer it needs is in ``ok`` and at least one of them
    reported it.
    """
    result: Counts = {}
    for smell in cat.values():
        if smell.severity == "off":
            continue
        name = SECTION_PREFIX + smell.id
        fast, full = producers_of(smell)
        for producers, section in ((fast, name), (full, name + FULL_SUFFIX)):
            if not producers or not all(p in ok for p in producers):
                continue
            ids = _summed(name, producers, produced)
            if ids is not None:
                result[section] = ids
    return dict(sorted(result.items()))
