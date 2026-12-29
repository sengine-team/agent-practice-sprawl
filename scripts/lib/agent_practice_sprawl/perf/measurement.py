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
from agent_practice_sprawl.perf.byte_counts import measure_bytes
from agent_practice_sprawl.readers.tool_result import ToolResult, failed, parse_text
from agent_practice_sprawl.readers.tools import run_tool
from agent_practice_sprawl.score_evidence import record_wall

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.config.perf import PerfBudget

TIMEOUT_S: Final = 1800.0
DEFAULT_CALLS: Final = 11
"""Ten timed runs and one warmup: what ``TIMEOUT_S`` allows for by default."""
MICROSECONDS: Final = 1_000_000
NO_OVERRIDE: Final = ""
"""An environment variable name that is never set, so ``run_tool`` runs the command as given."""
SUMMARY: Final = re.compile(r"^summary:\s*(\d+)", re.MULTILINE)
Values = dict[str, float]


def _run(root: Path, command: Sequence[str], timeout: float = TIMEOUT_S) -> ToolResult:
    return run_tool(NO_OVERRIDE, (command[0],), command[1:], root, timeout)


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


def _seconds(value: object) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not 0 <= value < 1e7
    ):
        raise ValueError("invalid duration")
    return float(value)


def _wall_metric(row: object, key: str) -> float:
    metric = row.get("time_wall_clock") if is_object(row) else None
    if not is_object(metric) or metric.get("unit") != "second":
        raise ValueError("missing wall clock in seconds")
    return _seconds(metric.get(key))


def _wall_times(text: str) -> tuple[float, list[float]]:
    data: object = json.loads(text)
    if (
        not is_object(data)
        or not is_list(results := data.get("results"))
        or not results
        or not is_object(first := results[0])
    ):
        raise ValueError("missing result")
    if data.get("schema_version") == 2:
        rows = first.get("measurements")
        if not is_list(rows) or not rows:
            raise ValueError("missing samples")
        samples: list[float] = []
        for row in rows:
            if (
                not is_object(row)
                or type(row.get("exit_code")) is not int
                or row["exit_code"] != 0
            ):
                raise ValueError("command failed")
            samples.append(_wall_metric(row, "value"))
        return _wall_metric(first.get("summary"), "mean"), samples
    times = first.get("times")
    return _seconds(first.get("mean")), [_seconds(v) for v in times] if is_list(
        times
    ) else []


def _wall(root: Path, b: PerfBudget) -> Values | ToolResult:
    runs = [] if b.runs is None else ["--runs", str(b.runs)]
    calls = b.warmup + (b.runs or DEFAULT_CALLS - 1)
    # Fewer calls keep the whole limit, so each may take longer.
    timeout = TIMEOUT_S * max(1, calls / DEFAULT_CALLS)
    with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-perf-") as scratch:
        out = Path(scratch) / "hyperfine.json"
        result = _run(
            root,
            [
                "hyperfine",
                "--export-json",
                str(out),
                "--warmup",
                str(b.warmup),
                *runs,
                shlex.join(b.command),
            ],
            timeout,
        )
        if not result.ok:
            return result
        try:
            text = out.read_text(encoding="utf-8")
        except OSError as error:
            return failed(f"hyperfine wrote no JSON: {error.strerror}")
    parsed = parse_text(text, _wall_times, "invalid hyperfine wall result")
    if isinstance(parsed, ToolResult):
        return parsed
    mean, samples = parsed
    if b.command == ("just", "ci"):
        record_wall(root, [v * 1000 for v in samples])
    return {b.name: mean * MICROSECONDS}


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
