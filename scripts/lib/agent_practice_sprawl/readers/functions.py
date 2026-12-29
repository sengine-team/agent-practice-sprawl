"""Measure function complexity by running lizard and mapping its CSV."""

from __future__ import annotations

import csv
import io
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.readers.signatures import (
    inherited_parameters as inherited_parameters,
    last_name as last_name,
    parameters as parameters,
)
from agent_practice_sprawl.readers.tool_result import ToolResult, parse_output
from agent_practice_sprawl.readers.tools import run_tool
from agent_practice_sprawl.root import TOOL_ROOT

if TYPE_CHECKING:
    from collections.abc import Sequence

LIZARD_ENV: Final = "AGENT_PRACTICE_SPRAWL_LIZARD"
LIZARD_ROWS: Final = TOOL_ROOT / "tools" / "lizard_rows.py"
"""Lizard with its shell reading and its nesting count repaired; see the script.

``--python`` keeps uv from taking an older one that the measured repo or ``UV_PYTHON``
names; lizard_rows.py runs on every version it allows.
"""
LIZARD_DEFAULT: Final = (
    "uv",
    "run",
    "--no-project",
    "--python",
    ">=3.9",
    "--with",
    "lizard==1.26.1",
    "python",
    str(LIZARD_ROWS),
)
NESTING_EXTENSION: Final = "-ENS"
LIZARD_TIMEOUT: Final = 15.0
MODULE_SCOPE: Final = "<module>"

# Lizard 1.26.1 --csv prints no header row. Its columns are:
# nloc, ccn, token, param, length, location, file, name, long_name, start, end,
# and with the -ENS (nested structures) extension a twelfth column, ns, the
# deepest nesting of control structures in the function.
POSITIONAL_COLUMNS: Final = (
    "nloc",
    "ccn",
    "token",
    "param",
    "length",
    "location",
    "file",
    "name",
    "long_name",
    "start",
    "end",
    "ns",
)
# Lizard misreads these C++20 constructs as function names.
FALSE_FUNCTIONS: Final = frozenset(
    {"requires", "decltype", "noexcept", "static_assert"}
)


@dataclass(frozen=True)
class FunctionMetric:
    path: str
    name: str
    ccn: int
    nloc: int
    line: int
    end_line: int
    params: int = 0
    nesting: int | None = None
    """Deepest nesting of control structures, or ``None`` when lizard gave none."""


def function_id(m: FunctionMetric) -> str:
    """Return the bare id ``path::name``.

    Overloads share this bare id. ``function_ids`` adds the ``#2``, ``#3``
    suffix, because a single metric cannot see its siblings.
    """
    return f"{m.path}::{m.name}"


def function_ids(
    metrics: Sequence[FunctionMetric],
) -> list[tuple[str, FunctionMetric]]:
    """Pair every metric with a unique id, keeping the input order.

    Within one file, the first function with a given bare id (by line order)
    keeps it. Later ones get ``#2``, ``#3``.
    """
    by_bare: dict[str, list[FunctionMetric]] = defaultdict(list)
    for m in metrics:
        by_bare[function_id(m)].append(m)
    suffixed: dict[FunctionMetric, str] = {}
    for bare, group in by_bare.items():
        for rank, m in enumerate(sorted(group, key=lambda x: (x.line, x.end_line)), 1):
            suffixed[m] = bare if rank == 1 else f"{bare}#{rank}"
    return [(suffixed[m], m) for m in metrics]


def innermost(
    funcs: Sequence[FunctionMetric], path: str, line: int
) -> FunctionMetric | None:
    """Return the innermost function containing ``line``, or ``None``."""
    best: FunctionMetric | None = None
    for m in funcs:
        if m.path != path or not m.line <= line <= m.end_line:
            continue
        if best is None or (m.end_line - m.line, -m.line) < (
            best.end_line - best.line,
            -best.line,
        ):
            best = m
    return best


def enclosing(funcs: Sequence[FunctionMetric], path: str, line: int) -> str:
    """Return the innermost function containing ``line``, or ``<module>``."""
    best = innermost(funcs, path, line)
    return best.name if best is not None else MODULE_SCOPE


def _columns(first_row: Sequence[str]) -> tuple[tuple[str, ...], bool]:
    """Return column names and whether the first row is a header."""
    if first_row and not first_row[0].strip().isdigit():
        return tuple(cell.strip().lower() for cell in first_row), True
    return POSITIONAL_COLUMNS, False


def parse_lizard_csv(text: str) -> list[FunctionMetric]:
    """Map lizard CSV rows to metrics, by header names or fixed positions."""
    rows = [row for row in csv.reader(io.StringIO(text)) if row]
    if not rows:
        return []
    names, has_header = _columns(rows[0])
    metrics: list[FunctionMetric] = []
    for row in rows[1 if has_header else 0 :]:
        cell = dict(zip(names, row, strict=False))
        name = cell["name"]
        if name in FALSE_FUNCTIONS:
            continue
        line = int(cell["start"]) if "start" in cell else int(cell["line"])
        nesting = cell.get("ns", "").strip()
        metrics.append(
            FunctionMetric(
                path=cell["file"],
                name=name,
                ccn=int(cell["ccn"]),
                nloc=int(cell["nloc"]),
                line=line,
                end_line=int(cell["end"]),
                params=int(cell["param"]) if "param" in cell else 0,
                nesting=int(nesting) if nesting else None,
            )
        )
    return metrics


def run_lizard(root: Path, paths: Sequence[str]) -> list[FunctionMetric] | ToolResult:
    """Run lizard on ``paths`` (repo-relative) and return metrics.

    Paths go through a temporary list file, never a shell string. A failed run
    returns its ``ToolResult``.
    """
    if not paths:
        return []
    with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-lizard-") as tmp:
        listing = Path(tmp) / "files.txt"
        listing.write_text("\n".join(paths) + "\n", encoding="utf-8")
        listing.chmod(0o644)
        result = run_tool(
            LIZARD_ENV,
            LIZARD_DEFAULT,
            ["--csv", NESTING_EXTENSION, "-f", str(listing)],
            root,
            LIZARD_TIMEOUT,
        )
    return parse_output(
        result,
        parse_lizard_csv,
        "lizard: unparseable output",
        (KeyError, ValueError, IndexError, csv.Error),
    )
