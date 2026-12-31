"""Shared pieces of the per-language smell sources: tally, batching, guards."""

from __future__ import annotations

import ast
import threading
from collections import defaultdict
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, TypeGuard

from agent_practice_sprawl.readers.functions import (
    MODULE_SCOPE,
    enclosing,
    function_ids,
    inherited_parameters,
)
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.smells.catalogue import SECTION_PREFIX
from agent_practice_sprawl.smells.entries import ONLY_IN_TESTS

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.readers.functions import FunctionMetric
    from agent_practice_sprawl.smells.entries import Smell

BATCH: Final = 400
"""Files per tool call, so a large repo cannot overflow the argument limit."""

Counts = dict[str, dict[str, int]]

LANGUAGE_SUFFIXES: Final[Mapping[str, frozenset[str]]] = {
    "python": frozenset({".py", ".pyi"}),
    "typescript": frozenset({".ts", ".tsx", ".mts", ".cts"}),
    "javascript": frozenset({".js", ".jsx", ".mjs", ".cjs"}),
    "rust": frozenset({".rs"}),
    "cpp": frozenset({".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx"}),
    "bash": frozenset({".sh", ".bash"}),
}
"""File suffixes of each catalogue language, for sources such as lizard that
read more languages than a smell's catalogue entry lists."""


def is_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def batches(files: Sequence[str]) -> Iterator[list[str]]:
    for start in range(0, len(files), BATCH):
        yield list(files[start : start + BATCH])


def tool_rules(
    cat: Mapping[str, Smell], index: Mapping[tuple[str, str], str], tool: str
) -> dict[str, str]:
    """Map each rule of ``tool`` that belongs to an enabled smell to its smell id."""
    return {
        rule: smell_id
        for (name, rule), smell_id in index.items()
        if name == tool and cat[smell_id].severity != "off"
    }


class Tally:
    """Counts places per section and identity.

    A ``(smell, path, line)`` counts once, however many rules fire on it. A
    smell whose ``in_tests`` is false, such as a comment, naming or placeholder
    smell, drops findings in test files and test code, and test smells drop
    them elsewhere by their ``kind`` (rulings 1b-D, 1b-K and 1b-M, decision 16).
    """

    def __init__(
        self,
        funcs: Sequence[FunctionMetric],
        test_files: Collection[str],
        cat: Mapping[str, Smell],
    ) -> None:
        self._funcs: Sequence[FunctionMetric] = funcs
        self._tests: frozenset[str] = frozenset(
            PurePosixPath(name).as_posix() for name in test_files
        )
        self._skip_in_tests: frozenset[str] = frozenset(
            smell.id for smell in cat.values() if not smell.in_tests
        )
        self._only_in_tests: frozenset[str] = frozenset(
            smell.id for smell in cat.values() if smell.kind in ONLY_IN_TESTS
        )
        self._places: set[tuple[str, str, int]] = set()
        self._lock: threading.Lock = threading.Lock()
        self.counts: Counts = defaultdict(lambda: defaultdict(int))

    def add(
        self, smell_id: str, path: str, line: int, *, test_code: bool = False
    ) -> None:
        """Count a place. ``test_code`` marks test code outside a test file,
        such as a Rust ``#[cfg(test)]`` module."""
        posix = PurePosixPath(path).as_posix()
        in_tests = test_code or posix in self._tests
        if in_tests and smell_id in self._skip_in_tests:
            return
        if not in_tests and smell_id in self._only_in_tests:
            return
        place = (smell_id, posix, line)
        identity = f"{posix}::{enclosing(self._funcs, posix, line)}"
        with self._lock:
            if place in self._places:
                return
            self._places.add(place)
            self.counts[SECTION_PREFIX + smell_id][identity] += 1


def unparsed(tool: str, paths: Collection[str]) -> ToolResult:
    return failed(f"{tool}: cannot parse {', '.join(sorted(paths))}")


PARAMETERS: Final = "too-many-parameters"
NESTING: Final = "deep-nesting"
FILE_COMPLEXITY: Final = "file-complexity"


def _in_languages(path: str, smell: Smell) -> bool:
    """Whether ``path``'s suffix belongs to one of the smell's catalogue languages."""
    suffix = PurePosixPath(path).suffix.lower()
    return any(suffix in LANGUAGE_SUFFIXES.get(name, ()) for name in smell.languages)


def _active_limits(cat: Mapping[str, Smell]) -> dict[str, tuple[int, Smell]]:
    """Map each enabled lizard smell id with a threshold to that threshold."""
    active: dict[str, tuple[int, Smell]] = {}
    for smell_id in (PARAMETERS, NESTING, FILE_COMPLEXITY):
        smell = cat.get(smell_id)
        if (
            smell is not None
            and smell.severity != "off"
            and smell.threshold is not None
        ):
            active[smell_id] = (smell.threshold, smell)
    return active


def _over_limit(
    active: Mapping[str, tuple[int, Smell]], smell_id: str, path: str, value: int | None
) -> bool:
    """Whether an enabled smell covers ``path`` and ``value`` is above its threshold."""
    if value is None or smell_id not in active:
        return False
    limit, smell = active[smell_id]
    return value > limit and _in_languages(path, smell)


def _own_params(root: Path | None, m: FunctionMetric) -> int:
    """How many parameters the function chose: none its base class fixes.

    An override that adds none counts 0. One that adds some counts them all.
    """
    if root is None or PurePosixPath(m.path).suffix not in {".py", ".pyi"}:
        return m.params
    try:
        tree = ast.parse((root / m.path).read_bytes())
    except (OSError, SyntaxError, ValueError):
        return m.params
    fixed = inherited_parameters(tree).get(m.line, set[str]())
    return 0 if len(fixed) >= m.params else m.params


def function_smells(
    funcs: Sequence[FunctionMetric],
    cat: Mapping[str, Smell],
    root: Path | None = None,
) -> dict[str, dict[str, int]]:
    """Count too-many-parameters, deep-nesting and file-complexity from lizard.

    The result maps ``smell-<id>`` to ``{identity: count}``. A function over a
    threshold counts 1 under ``<path>::<function>``, with the ``#2`` suffix of
    ``function_ids`` for overloads. A file whose functions' cyclomatic
    complexity sums to more than the threshold counts 1 under
    ``<path>::<module>``. Values must be greater than the threshold to fire.
    A smell that is ``off`` gets no section. A function with no nesting value
    never fires deep-nesting. ``self``, ``cls`` and ``this`` count as
    parameters, as lizard counts them. With ``root``, a Python method whose
    base class fixes its parameters is not counted for them. A smell counts only files whose suffix
    belongs to one of its catalogue languages; all three list every catalogue
    language, Bash included, so a file in a language lizard reads but the
    catalogue does not, such as Go, fires none. Exempt files are the caller's
    to drop.
    """
    active = _active_limits(cat)
    sections: dict[str, dict[str, int]] = {
        SECTION_PREFIX + smell_id: {} for smell_id in active
    }
    totals: dict[str, int] = defaultdict(int)
    for identity, m in function_ids(funcs):
        totals[m.path] += m.ccn
        if _over_limit(active, NESTING, m.path, m.nesting):
            sections[SECTION_PREFIX + NESTING][identity] = 1
        if _over_limit(active, PARAMETERS, m.path, m.params) and _over_limit(
            active, PARAMETERS, m.path, _own_params(root, m)
        ):
            sections[SECTION_PREFIX + PARAMETERS][identity] = 1
    for path, total in totals.items():
        if _over_limit(active, FILE_COMPLEXITY, path, total):
            sections[SECTION_PREFIX + FILE_COMPLEXITY][f"{path}::{MODULE_SCOPE}"] = 1
    return sections
