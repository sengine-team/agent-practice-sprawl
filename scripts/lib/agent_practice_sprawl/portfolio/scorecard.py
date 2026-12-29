"""The weekly scorecard: one row per charter repo, read from its ``measure --json``.

Sources not run are those unavailable to ``measure`` within 180 s; ``check``
allows 20 s by default, so it can miss more. Seeded debt is the baseline at
``HEAD`` plus dated exceptions; its weekly change comes from earlier snapshots.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from statistics import median
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import BaselineError, parse_baseline
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.names import STATE
from agent_practice_sprawl.portfolio.tools.repos import run_git
from agent_practice_sprawl.readers.tools import ToolResult, failed, run_tool
from agent_practice_sprawl.score_evidence import weekly

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from agent_practice_sprawl.config import Config

type Json = dict[str, object]
type Measurer = Callable[[Path], ToolResult]

MEASURE_ENV: Final = "AGENT_PRACTICE_SPRAWL_SCORECARD_MEASURE"
MEASURE_TIMEOUT: Final = 1800.0
BASELINE_PATH: Final = f"{STATE}/baseline.json"
UNPACKAGED: Final = "graph_unpackaged_python"
MAX_IN_KEY: Final = "max_module_fan_in"
MAX_OUT_KEY: Final = "max_module_fan_out"
GATE: Final = ("just", "ci")
_BOOT: Final = (
    "import sys; sys.path.insert(0, sys.argv.pop(1)); "
    "from agent_practice_sprawl.cli import main; sys.exit(main(sys.argv[1:]))"
)


def run_measure(path: Path) -> ToolResult:
    """``agent-practice-sprawl measure --json`` in ``path``, run by this Python."""
    lib = str(Path(__file__).resolve().parent.parent.parent)
    default = (sys.executable, "-c", _BOOT, lib)
    return run_tool(
        MEASURE_ENV,
        default,
        ("measure", "--json", "--budget-seconds", "180"),
        path,
        MEASURE_TIMEOUT,
    )


def _ints(value: object) -> list[int]:
    if not is_object(value):
        return []
    return [v for v in value.values() if isinstance(v, int) and not isinstance(v, bool)]


def _baseline(path: Path) -> tuple[int, dict[str, int]] | str:
    """Seeded baseline items at ``HEAD`` and the ``perf`` values, or an error."""
    shown = run_git(("show", f"HEAD:{BASELINE_PATH}"), path)
    if not shown.ok:
        return 0, {}
    try:
        b = parse_baseline(shown.stdout)
    except BaselineError as error:
        return str(error)
    perf = {ident: e.value for ident, e in b.sections.get("perf", {}).items()}
    items = sum(len(ids) for name, ids in b.sections.items() if name != "perf")
    return items, perf


def _gate_baseline_ms(cfg: Config, perf: dict[str, int]) -> int | None:
    """The committed mean of the ``just ci`` wall budget, which is in microseconds."""
    for budget in cfg.perf:
        if budget.kind == "wall" and budget.command == GATE and budget.name in perf:
            return round(perf[budget.name] / 1000)
    return None


def dated_exceptions(cfg: Config) -> int:
    """Charter ``exceptions`` (always dated) plus ``[[exception]]`` entries with ``expires``."""
    charter = sum(len(m.exceptions) for m in cfg.modules)
    return charter + sum(1 for e in cfg.exceptions if e.expires is not None)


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


def scorecard_row(
    name: str, path: Path, cfg: Config, measure: Measurer = run_measure
) -> Json:
    """One repo's row; a failed measurement or baseline leaves an ``error`` field."""
    row: Json = {"repo": name, "mode": cfg.mode, "perf_budgets": len(cfg.perf)}
    row.update(weekly(path))
    seeded = _baseline(path)
    if isinstance(seeded, str):
        row["error"] = seeded
        return row
    items, perf = seeded
    exceptions = dated_exceptions(cfg)
    row |= {"baseline_items": items, "dated_exceptions": exceptions}
    row |= {"seeded_debt": items + exceptions, "perf_values": perf}
    row["gate_baseline_ms"] = _gate_baseline_ms(cfg, perf)
    result = measure(path)
    data: object = None
    if result.ok:
        try:
            data = json.loads(result.stdout)
        except ValueError:
            result = failed("measure --json: output is not JSON")
    if not is_object(data):
        row["error"] = result.error or "measure --json: output is not an object"
        return row
    return row | _measurement_fields(data)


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


def _measurement_fields(data: Json) -> Json:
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


def _week(text: object) -> tuple[int, int] | None:
    try:
        year, week, _ = date.fromisoformat(str(text)).isocalendar()
    except ValueError:
        return None
    return year, week


def add_weekly_deltas(snapshot: Json, day: date, earlier: Sequence[Json]) -> None:
    """Set ``seeded_debt_delta`` from the newest snapshot of an earlier ISO week.

    ``earlier`` is newest first; ``None`` when no earlier week has the repo's row.
    """
    this_week = day.isocalendar()[:2]
    rows = snapshot.get("scorecard")
    for row in [r for r in rows if is_object(r)] if is_list(rows) else []:
        row["seeded_debt_delta"] = None
        for snap in earlier:
            week = _week(snap.get("date"))
            if week is None or week >= this_week:
                continue
            old = _row_for(snap, row.get("repo"))
            if old is not None:
                now, before = row.get("seeded_debt"), old.get("seeded_debt")
                if isinstance(now, int) and isinstance(before, int):
                    row["seeded_debt_delta"] = now - before
                break


def _row_for(snap: Json, repo: object) -> Json | None:
    rows = snap.get("scorecard")
    for item in rows if is_list(rows) else []:
        if is_object(item) and item.get("repo") == repo:
            return item
    return None


def _cell(value: object) -> str:
    if value is None:
        return "-"
    if is_list(value):
        return ", ".join(str(v) for v in value) or "none"
    if is_object(value):
        return ", ".join(f"{k} {v}" for k, v in value.items()) or "none"
    return str(value)


COLUMNS: Final = (
    ("repo", "Repo"),
    ("mode", "Mode"),
    ("graph_outside_files", "Outside graph"),
    ("unavailable_sources", "Sources not run"),
    ("seeded_debt", "Seeded debt"),
    ("seeded_debt_delta", "Weekly change"),
    ("largest_module_lines", "Largest module"),
    ("median_module_lines", "Median module"),
    ("largest_test_module_lines", "Largest test module"),
    ("max_fan_in", "Max fan-in"),
    ("max_fan_out", "Max fan-out"),
    ("graph_coverage_pct", "Graph coverage %"),
    ("claimed_test_lines_pct", "Claimed test lines %"),
    ("selected_runs_pct", "Selective runs %"),
    ("gate_baseline_ms", "CI baseline ms"),
    ("gate_mean_ms", "CI mean ms"),
    ("gate_variance_ms2", "CI variance ms²"),
    ("gate_samples", "CI samples"),
    ("architecture_counts", "Architecture entries"),
    ("error", "Error"),
)


def scorecard_lines(snapshot: Json) -> list[str]:
    """The scorecard as a Markdown table; empty when no repo has a charter."""
    rows = snapshot.get("scorecard")
    items = [r for r in rows if is_object(r)] if is_list(rows) else []
    if not items:
        return []
    head = "| " + " | ".join(title for _, title in COLUMNS) + " |"
    rule = "|" + " --- |" * len(COLUMNS)
    body = [
        "| " + " | ".join(_cell(r.get(key)) for key, _ in COLUMNS) + " |" for r in items
    ]
    return [head, rule, *body, *_debt_not_falling(items)]


def _debt_not_falling(rows: Sequence[Json]) -> list[str]:
    """Name each repo whose seeded debt did not fall, or whose change is unknown."""
    held = [
        f"{row.get('repo')} ({delta:+d})"
        for row in rows
        if isinstance(delta := row.get("seeded_debt_delta"), int)
        and delta >= 0
        and row.get("seeded_debt")
    ]
    unknown = [
        str(row.get("repo"))
        for row in rows
        if row.get("seeded_debt_delta") is None and row.get("seeded_debt") != 0
    ]
    lines: list[str] = []
    if held:
        text = "Seeded debt must fall each week. It did not in"
        lines += ["", f"{text}: {', '.join(held)}."]
    if unknown:
        text = "The weekly change in seeded debt is unknown for"
        lines += ["", f"{text}: {', '.join(unknown)}."]
    return lines
