"""Count lines per file and per module."""

from __future__ import annotations

from collections import Counter
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final
from weakref import WeakKeyDictionary

from agent_practice_sprawl.config.crossings import declares_public_import
from agent_practice_sprawl.files import matches

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

    from agent_practice_sprawl.config.model import Config, Module

_MODULE_OF_CACHE: WeakKeyDictionary[Config, dict[str, str]] = WeakKeyDictionary()

UNASSIGNED: Final = "unassigned"
TESTS_MODULE: Final = "tests"
TEST_MODULE_PREFIX: Final = "tests."
BINARY_SNIFF_BYTES: Final = 8192


def count_lines(root: Path, paths: Sequence[str]) -> dict[str, int]:
    """Count non-blank lines per path. Binary files count 0."""
    counts: dict[str, int] = {}
    for path in paths:
        data = (root / path).read_bytes()
        if b"\0" in data[:BINARY_SNIFF_BYTES]:
            counts[path] = 0
            continue
        text = data.decode("utf-8", errors="replace")
        counts[path] = sum(1 for line in text.splitlines() if line.strip())
    return counts


def module_of(cfg: Config, path: str) -> str:
    """Return the first module whose paths match, or ``unassigned``."""
    cache = _MODULE_OF_CACHE.get(cfg)
    if cache is None:
        cache = {}
        _MODULE_OF_CACHE[cfg] = cache
    cached = cache.get(path)
    if cached is not None:
        return cached
    for module in cfg.modules:
        if matches(path, module.paths):
            cache[path] = module.name
            return module.name
    cache[path] = UNASSIGNED
    return UNASSIGNED


def is_declared_import(
    cfg: Config, importer: Module | None, target: Module | None, path: str
) -> bool:
    """Whether a resolved crossing can skip the import ratchets."""
    return (
        importer is not None
        and target is not None
        and declares_public_import(cfg, importer, target)
        and matches(path, target.public or ())
    )


def module_of_test(cfg: Config, path: str) -> str | None:
    """Return the first module whose ``tests`` globs match, else ``tests`` or None."""
    for module in cfg.modules:
        if matches(path, module.tests):
            return module.name
    return TESTS_MODULE if any(m.name == TESTS_MODULE for m in cfg.modules) else None


def module_lines(
    cfg: Config,
    counts: dict[str, int],
    test_counts: dict[str, int] | None = None,
) -> dict[str, int]:
    """Sum line counts per module. Every module and ``unassigned`` appears.

    A test file counts toward one module at most, the one ``module_of_test``
    names. It never counts toward ``unassigned``.
    """
    totals = {module.name: 0 for module in cfg.modules}
    totals[UNASSIGNED] = 0
    for path, lines in counts.items():
        name = module_of(cfg, path)
        totals[name] = totals.get(name, 0) + lines
    for path, lines in (test_counts or {}).items():
        name = module_of_test(cfg, path)
        if name is not None:
            totals[name] += lines
    return totals


def large_files(counts: dict[str, int], warn_lines: int) -> dict[str, int]:
    """Return the files with more than ``warn_lines`` lines."""
    return {path: lines for path, lines in counts.items() if lines > warn_lines}


def folders_above_limit(paths: Iterable[str], limit: int) -> dict[str, int]:
    """Count direct files in each folder and keep those above the limit."""
    if not limit:
        return {}
    counts = Counter(PurePosixPath(path).parent.as_posix() for path in paths)
    return {folder: count for folder, count in counts.items() if count > limit}


def is_test_module(name: str) -> bool:
    """True for the catch-all ``tests`` module and any ``tests.<module>``."""
    return name == TESTS_MODULE or name.startswith(TEST_MODULE_PREFIX)


def large_modules(
    cfg: Config, totals: dict[str, int], source: dict[str, int]
) -> dict[tuple[str, str], int]:
    """Return ``(module, "source" | "test")`` to its lines when above the limit.

    Source lines and test lines are judged apart, each against
    ``cfg.module_warn_lines``. Totals include a module's attached tests
    (``Module.tests`` globs), so a module's test lines are its total less its
    source lines. Neither kind hides the other: 1500 source lines with 1500 test
    lines warn about nothing, and 2100 source lines warn however small the
    tests are. ``unassigned`` is a catch-all, not a module, and is skipped.
    """
    found: dict[tuple[str, str], int] = {}
    limit = cfg.module_warn_lines
    for name, total in totals.items():
        if name == UNASSIGNED:
            continue
        own = source.get(name, 0)
        if own > limit:
            found[(name, "source")] = own
        if total - own > limit:
            found[(name, "test")] = total - own
    return found
