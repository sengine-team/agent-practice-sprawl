"""Section ``module-weight``: source decision limit and test code-line limit.

A source module may hold at most ``[growth] module_decision_limit`` decisions
(sum of ``ccn - 1`` over lizard functions, or 1 decision per 4 nonblank lines
for shell and QML). CSS, HTML, data and fixture files count 0 decisions.
A test module (``tests.<name>``) may hold at most 2,500 nonblank lines of
programming-language files. ``unassigned`` and ``tests`` are skipped.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final, Protocol

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.files import SOURCE_SUFFIXES
from agent_practice_sprawl.lines import (
    count_lines,
    is_test_module,
    module_of,
    module_of_test,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.config import Config

MODULE_WEIGHT: Final = "module-weight"
TEST_LINE_LIMIT: Final = 2500
FALLBACK_LINES_PER_DECISION: Final = 4
FALLBACK_SUFFIXES: Final = frozenset(
    {".sh", ".bash", ".zsh", ".ksh", ".fish", ".bats", ".qml"}
)
CODE_SUFFIXES: Final = SOURCE_SUFFIXES | FALLBACK_SUFFIXES


class Func(Protocol):
    """One measured function, as lizard gives it."""

    @property
    def path(self) -> str: ...
    @property
    def ccn(self) -> int: ...


def _suffix(path: str) -> str:
    return PurePosixPath(path).suffix.lower()


def _is_counted_source_module(mod: str) -> bool:
    return mod not in CHARTERLESS_MODULES and not is_test_module(mod)


def source_decisions(
    root: Path,
    cfg: Config,
    funcs: Sequence[Func],
    source_files: Sequence[str],
) -> Counter[str]:
    """Return total decision count per non-test, non-charterless source module."""
    decisions: Counter[str] = Counter()
    source_set = set(source_files)
    for fn in funcs:
        if fn.path not in source_set or _suffix(fn.path) in FALLBACK_SUFFIXES:
            continue
        mod = module_of(cfg, fn.path)
        if _is_counted_source_module(mod):
            decisions[mod] += max(0, fn.ccn - 1)
    fallback_paths = [p for p in source_files if _suffix(p) in FALLBACK_SUFFIXES]
    for path, lines in count_lines(root, fallback_paths).items():
        mod = module_of(cfg, path)
        if _is_counted_source_module(mod):
            decisions[mod] += lines // FALLBACK_LINES_PER_DECISION
    return decisions


def _test_code_lines(
    root: Path, cfg: Config, test_files: Sequence[str]
) -> Counter[str]:
    test_code_paths = [p for p in test_files if _suffix(p) in CODE_SUFFIXES]
    totals: Counter[str] = Counter()
    for path, lines in count_lines(root, test_code_paths).items():
        mod = module_of_test(cfg, path)
        if mod is not None and mod not in CHARTERLESS_MODULES and is_test_module(mod):
            totals[mod] += lines
    return totals


def module_weight(
    root: Path,
    cfg: Config,
    funcs: Sequence[Func],
    source_files: Sequence[str],
    test_files: Sequence[str],
) -> dict[str, int]:
    """Return over-limit modules mapped to their decision count or test lines."""
    limit = cfg.module_decision_limit
    if limit is None:
        return {}
    decisions = source_decisions(root, cfg, funcs, source_files)
    test_totals = _test_code_lines(root, cfg, test_files)
    counts: dict[str, int] = {
        mod: total for mod, total in decisions.items() if total > limit
    }
    counts.update(
        {mod: total for mod, total in test_totals.items() if total > TEST_LINE_LIMIT}
    )
    return counts


def weight_detail(
    section: str, ident: str, value: int, was: str, cfg: Config
) -> str | None:
    """The finding detail for ``module-weight``, else ``None``."""
    if section != MODULE_WEIGHT:
        return None
    if is_test_module(ident):
        return (
            f"{value} test code lines (baseline {was}, limit {TEST_LINE_LIMIT}); "
            "split the test module"
        )
    return (
        f"{value} decisions (baseline {was}, limit {cfg.module_decision_limit}); "
        "split the module"
    )
