"""The scorecard's figures from one measurement."""

from __future__ import annotations

from statistics import median
from typing import Final

from agent_practice_sprawl.jsonshape import is_object

type Json = dict[str, object]
UNPACKAGED: Final = "graph_unpackaged_python"
MAX_IN_KEY: Final = "max_module_fan_in"
MAX_OUT_KEY: Final = "max_module_fan_out"


def _ints(value: object) -> list[int]:
    if not is_object(value):
        return []
    return [v for v in value.values() if isinstance(v, int) and not isinstance(v, bool)]


def _share(extra: object, numerator: str, denominator: str) -> float | None:
    if not is_object(extra):
        return None
    n, d = extra.get(numerator), extra.get(denominator)
    if type(n) is int and type(d) is int and d > 0 and 0 <= n <= d:
        return round(100 * n / d, 1)
    return None


def _signals(counts: object) -> dict[str, int]:
    result: dict[str, int] = {}
    if is_object(counts):
        for section in (
            "module-cycles",
            "write-capability",
            "write-ownership",
            "module-cohesion",
            "module-shallow",
            "contract-drift",
            "adr-trace",
            "private-access",
            "toctou",
        ):
            values = counts.get(section)
            if is_object(values):
                result[section] = len(values)
    return result


def _graph_outside_files(extra: object) -> int | None:
    """Use the measured file count, falling back to gaps for older snapshots."""
    if not is_object(extra):
        return 0
    source, covered = extra.get("source_files"), extra.get("graph_files")
    if type(covered) is int and type(source) is int:
        return source - covered
    if source is not None:
        return None
    shell = extra.get("graph_unresolved_shell")
    gaps = len({k.rpartition(":")[0] for k in shell}) if is_object(shell) else 0
    unpackaged = extra.get(UNPACKAGED)
    return gaps + (unpackaged if isinstance(unpackaged, int) else 0)


def _module_sizes(data: Json) -> tuple[list[int], list[int]]:
    """Source lines and test lines per module, leaving out modules with none."""
    total, source = data.get("module_lines"), data.get("module_source_lines")
    if not is_object(total) or not is_object(source):
        return [], []
    tests = [
        n - s
        for name, n in total.items()
        if isinstance(n, int) and isinstance(s := source.get(name, 0), int)
    ]
    return [n for n in _ints(source) if n], [n for n in tests if n]


def _largest_test_module(extra: object, tests: list[int]) -> int | None:
    """The most test lines in a module, or ``None`` when some belong to no module."""
    total = extra.get("test_lines") if is_object(extra) else None
    if isinstance(total, int) and total > sum(tests):
        return None
    return max(tests, default=0)


def measurement_fields(data: Json) -> Json:
    source, tests = _module_sizes(data)
    extra = data.get("extra")
    counts = data.get("counts")
    unavailable = data.get("unavailable")
    return {
        "graph_outside_files": _graph_outside_files(extra),
        "graph_coverage_pct": _share(extra, "graph_files", "source_files"),
        "claimed_test_lines_pct": _share(extra, "claimed_test_lines", "test_lines"),
        "architecture_counts": _signals(counts),
        "unavailable_sources": sorted(unavailable) if is_object(unavailable) else [],
        "largest_module_lines": max(source, default=0),
        "median_module_lines": round(median(source)) if source else 0,
        "largest_test_module_lines": _largest_test_module(extra, tests),
        "max_fan_in": extra.get(MAX_IN_KEY) if is_object(extra) else None,
        "max_fan_out": extra.get(MAX_OUT_KEY) if is_object(extra) else None,
    }
