"""Measure one ``[[perf]]`` budget: run its command or walk its paths.

Each kind gives integer-valued floats by key. A tool that is missing, exits
nonzero, times out or prints something unparseable gives a failed ``ToolResult``,
which ``perf`` reports as unavailable. A ``wall`` mean is in microseconds.
"""

from __future__ import annotations

import json
import re
import shlex
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.perf_bytes import measure_bytes
from agent_practice_sprawl.tools import ToolResult, failed, parse_text, run_tool

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.perf_config import PerfBudget

TIMEOUT_S: Final = 1800.0
MICROSECONDS: Final = 1_000_000
NO_OVERRIDE: Final = ""
"""An environment variable name that is never set, so ``run_tool`` runs the command as given."""
SUMMARY: Final = re.compile(r"^summary:\s*(\d+)", re.MULTILINE)
Values = dict[str, float]


def _run(root: Path, command: Sequence[str]) -> ToolResult:
    return run_tool(NO_OVERRIDE, (command[0],), command[1:], root, TIMEOUT_S)


def _instructions(root: Path, b: PerfBudget) -> Values | ToolResult:
    with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-perf-") as scratch:
        out = Path(scratch) / "callgrind.out"
        result = _run(
            root,
            ["valgrind", "--tool=callgrind", f"--callgrind-out-file={out}", *b.command],
        )
        if not result.ok:
            return result
        try:
            text = out.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            return failed(f"valgrind wrote no callgrind output: {error.strerror}")
    found = SUMMARY.search(text)
    if found is None:
        return failed("callgrind output has no summary line")
    return {b.name: float(found.group(1))}


def _int_counts(line: str) -> Values:
    data: object = json.loads(line)
    if not is_object(data):
        raise ValueError(line)
    counts: Values = {}
    for key, value in data.items():
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(line)
        counts[key] = float(value)
    return counts


def _count(root: Path, b: PerfBudget) -> Values | ToolResult:
    result = _run(root, b.command)
    if not result.ok:
        return result
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    last = lines[-1].strip() if lines else ""
    return parse_text(
        last, _int_counts, f"last line is not a JSON object of integers: {last!r}"
    )


def _mean_us(text: str) -> float:
    data: object = json.loads(text)
    results = data.get("results") if is_object(data) else None
    first: object = results[0] if is_list(results) and results else None
    mean = first.get("mean") if is_object(first) else None
    if isinstance(mean, bool) or not isinstance(mean, (int, float)):
        raise ValueError(text)
    return float(mean * MICROSECONDS)


def _wall(root: Path, b: PerfBudget) -> Values | ToolResult:
    with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-perf-") as scratch:
        out = Path(scratch) / "hyperfine.json"
        result = _run(
            root,
            [
                "hyperfine",
                "--export-json",
                str(out),
                "--warmup",
                "1",
                shlex.join(b.command),
            ],
        )
        if not result.ok:
            return result
        try:
            text = out.read_text(encoding="utf-8")
        except OSError as error:
            return failed(f"hyperfine wrote no JSON: {error.strerror}")
    mean = parse_text(text, _mean_us, "hyperfine JSON has no results[0].mean")
    return mean if isinstance(mean, ToolResult) else {b.name: mean}


def run_budget(root: Path, b: PerfBudget) -> Values | ToolResult:
    """Measure one budget. Keys are the budget name, or the count keys of a ``count``.

    A failed result means the tool was unavailable: not installed, a nonzero
    exit (its last stderr line), a timeout, or output that could not be parsed.
    A ``wall`` mean is in microseconds.
    """
    match b.kind:
        case "instructions":
            return _instructions(root, b)
        case "count":
            return _count(root, b)
        case "bytes":
            return measure_bytes(root, b)
        case "wall":
            return _wall(root, b)
