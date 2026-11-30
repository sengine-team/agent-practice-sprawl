"""Count lines per file and per module."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config

UNASSIGNED: Final = "unassigned"
TESTS_MODULE: Final = "tests"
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
    for module in cfg.modules:
        if matches(path, module.paths):
            return module.name
    return UNASSIGNED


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
