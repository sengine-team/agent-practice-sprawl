"""Smells from the shared ast-grep scan; ast-grep is never run here.

The ``astgrep`` source scans source and test files once, skipping generated
and vendored files, and stores every match. This module reads the matches
whose rule id starts with ``smell-`` and maps each rule to its smell through
``rule_index``. Each smell reports in its own section ``smell-<id>``, with the
identity ``<path>::<enclosing function>`` (``<module>`` at top level) mapped to
a count of places.

How a match counts depends on the smell's catalogue threshold and the
match's captures, never on a rule id:

- A smell with no threshold counts each match as a place.
- A match that captures ``OPS`` is one boolean expression with only its
  operators kept. It is a place when its operator count is over the threshold.
- Other matches of a smell with a threshold are one statement each, such as a
  ``return``. They are grouped by function, and a function with more than the
  threshold is one place, at its first match. The function is the innermost
  lizard metric holding the line; with none, it is the ``FN`` capture with
  its start line, and with neither it is the module.
- A naming match that captures no ``NAME`` is a module named by its file, so
  it counts at module scope even when a function starts on line 1.
- A match that captures ``STEM`` different from ``NAME`` counts only when a
  function named ``STEM`` is defined in the same file, as lizard reports it.
  So ``parse_2`` counts beside ``parse``, but ``utf_8`` alone does not.
- A match that captures ``VERSION_BASE`` different from ``NAME`` is a
  versioned name. It does not count when another match in the same file has
  the same ``VERSION_BASE`` and another ``NAME``, so ``encode_v1`` beside
  ``encode_v2`` is a set of versions, not a leftover copy (decision 16).
- A match that captures ``TEST_MODULE`` is test code, such as a Rust
  ``#[cfg(test)]`` module, wherever its file lives.
"""

from __future__ import annotations

import re
from heapq import heappop, heappush
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.smells.catalogue import SECTION_PREFIX, rule_index
from agent_practice_sprawl.smells.common import Counts, Tally, tool_rules
from agent_practice_sprawl.smells.explained import without_explained

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.readers.functions import FunctionMetric
    from agent_practice_sprawl.readers.matches import Match
    from agent_practice_sprawl.smells.entries import Smell

AST_GREP: Final = "ast-grep"
RULE_PREFIX: Final = "smell-"
NAME: Final = "NAME"
STEM: Final = "STEM"
VERSION_BASE: Final = "VERSION_BASE"
FUNCTION: Final = "FN"
OPERATORS: Final = "OPS"
TEST_MODULE: Final = "TEST_MODULE"
MODULE_LINE: Final = 0
"""A line no function holds, so the tally names the module."""
_OPERATOR: Final = re.compile(r"&&|\|\||\b(?:and|or)\b")
_SCOPE: Final = re.compile(r"::|\.")

type _Versions = dict[tuple[str, str], set[str]]
"""``(path, version base)`` to the versioned names matched with that base."""
type _MetricsByPath = dict[str, list[FunctionMetric]]
"""Lizard metrics partitioned by path while preserving their input order."""
type _MetricAt = dict[tuple[str, int], FunctionMetric | None]
"""The innermost lizard metric for each queried file line."""
type _Group = tuple[str, int, int, str | None]
"""``(path, start, end, captured name)``: a lizard function's lines, or the
captured function's start line twice with its name, or zeros for the module."""


def operator_count(text: str) -> int:
    """Count ``&&``, ``||``, ``and`` and ``or`` in a rule's ``OPS`` capture."""
    return len(_OPERATOR.findall(text))


def _group(metrics: _MetricAt, found: Match) -> _Group:
    metric = metrics[(found.path, found.line)]
    if metric is not None:
        return (found.path, metric.line, metric.end_line, None)
    name = found.captures.get(FUNCTION)
    start = found.capture_lines.get(FUNCTION, 0)
    return (found.path, start, start, name)


def _defined(funcs: Sequence[FunctionMetric]) -> dict[str, set[str]]:
    """Map each path to the bare names of the functions lizard found there."""
    names: dict[str, set[str]] = {}
    for metric in funcs:
        names.setdefault(metric.path, set()).add(_SCOPE.split(metric.name)[-1])
    return names


def _metrics_by_path(funcs: Sequence[FunctionMetric]) -> _MetricsByPath:
    """Partition lizard metrics once for the repeated per-match lookup."""
    by_path: _MetricsByPath = {}
    for metric in funcs:
        by_path.setdefault(metric.path, []).append(metric)
    return by_path


def _metrics_at(funcs: _MetricsByPath, found: Sequence[Match]) -> _MetricAt:
    """Resolve queried lines by sweeping each file's active function spans."""
    lines: dict[str, set[int]] = {}
    for item in found:
        lines.setdefault(item.path, set()).add(item.line)
    result: _MetricAt = {}
    for path, queried in lines.items():
        ordered = sorted(
            enumerate(funcs.get(path, ())), key=lambda item: (item[1].line, item[0])
        )
        active: list[tuple[int, int, int, FunctionMetric]] = []
        next_metric = 0
        for line in sorted(queried):
            while next_metric < len(ordered) and ordered[next_metric][1].line <= line:
                index, metric = ordered[next_metric]
                heappush(
                    active,
                    (
                        metric.end_line - metric.line,
                        -metric.line,
                        index,
                        metric,
                    ),
                )
                next_metric += 1
            while active and active[0][3].end_line < line:
                heappop(active)
            result[path, line] = active[0][3] if active else None
    return result


def _version_base(item: Match) -> str | None:
    """The match's ``VERSION_BASE`` when it differs from its ``NAME``."""
    base = item.captures.get(VERSION_BASE)
    if base is None or base == item.captures.get(NAME):
        return None
    return base


def _versions(matches: Sequence[Match], rules: Mapping[str, str]) -> _Versions:
    """Group the versioned names of enabled smells by file and version base."""
    versions: _Versions = {}
    for item in matches:
        base = _version_base(item)
        name = item.captures.get(NAME)
        if base is None or name is None or item.rule not in rules:
            continue
        versions.setdefault((item.path, base), set()).add(name)
    return versions


def _count_per_function(
    smell: Smell,
    found: Sequence[Match],
    metrics: _MetricAt,
    tally: Tally,
) -> None:
    """Add one place per function with more matches than the threshold."""
    threshold = smell.threshold
    if threshold is None:
        return
    groups: dict[_Group, list[Match]] = {}
    for item in found:
        groups.setdefault(_group(metrics, item), []).append(item)
    for members in groups.values():
        if len(members) > threshold:
            first = min(members, key=lambda item: item.line)
            tally.add(
                smell.id,
                first.path,
                first.line,
                test_code=TEST_MODULE in first.captures,
            )


def _counts(
    smell: Smell,
    item: Match,
    defined: Mapping[str, set[str]],
    versions: _Versions,
) -> bool:
    """Whether a match outside the per-function counts is a place."""
    ops = item.captures.get(OPERATORS)
    if ops is not None:
        return smell.threshold is not None and operator_count(ops) > smell.threshold
    base = _version_base(item)
    if base is not None and len(versions.get((item.path, base), ())) > 1:
        return False
    stem = item.captures.get(STEM)
    if stem is not None and stem != item.captures.get(NAME):
        return stem in defined.get(item.path, set())
    return True


def astgrep_smells(
    matches: Sequence[Match],
    cat: Mapping[str, Smell],
    funcs: Sequence[FunctionMetric],
    *,
    test_files: Collection[str] = (),
    root: Path | None = None,
) -> Counts:
    """Count the ast-grep smells in ``matches`` per smell, then identity.

    The result maps ``smell-<id>`` to ``{<path>::<function>: count}``. Every
    smell that is not ``off`` and has an ast-grep source gets a section, empty
    when nothing was found; a smell that is ``off`` gets none. Comment and
    naming smells ignore ``test_files`` and test modules, and test smells
    count only there. Placeholders, whose catalogue entry sets
    ``in_tests = false``, ignore them too. With ``root``, an ignored failure
    whose reason is in a comment beside it is left out.
    """
    matches = without_explained(root, matches)
    rules = tool_rules(cat, rule_index(cat), AST_GREP)
    tally = Tally(funcs, test_files, cat)
    metrics_by_path = _metrics_by_path(funcs)
    defined = _defined(funcs)
    versions = _versions(matches, rules)
    per_function: dict[str, list[Match]] = {}
    for item in matches:
        if not item.rule.startswith(RULE_PREFIX):
            continue
        smell_id = rules.get(item.rule)
        if smell_id is None:
            continue
        smell = cat[smell_id]
        if smell.threshold is not None and OPERATORS not in item.captures:
            per_function.setdefault(smell_id, []).append(item)
            continue
        if not _counts(smell, item, defined, versions):
            continue
        line = item.line
        if smell.kind == "naming" and NAME not in item.captures:
            line = MODULE_LINE
        tally.add(smell.id, item.path, line, test_code=TEST_MODULE in item.captures)
    function_matches = [item for found in per_function.values() for item in found]
    metrics_at = _metrics_at(metrics_by_path, function_matches)
    for smell_id, found in per_function.items():
        _count_per_function(cat[smell_id], found, metrics_at, tally)
    sections = sorted({SECTION_PREFIX + smell_id for smell_id in rules.values()})
    return {name: dict(tally.counts.get(name, {})) for name in sections}
