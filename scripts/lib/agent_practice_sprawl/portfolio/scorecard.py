"""The weekly scorecard: one row per charter repo, read from its ``measure --json``.

Sources not run are those unavailable to ``measure`` within 180 s; ``check``
allows 20 s by default, so it can miss more. Seeded debt is the baseline at
``HEAD`` plus dated exceptions; its weekly change comes from earlier snapshots.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import BaselineError, parse_baseline
from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.names import STATE
from agent_practice_sprawl.portfolio.module_figures import Json, measurement_fields
from agent_practice_sprawl.portfolio.tools.repo_git import run_git
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.readers.tools import run_tool
from agent_practice_sprawl.score_evidence import weekly

if TYPE_CHECKING:
    from collections.abc import Callable

    from agent_practice_sprawl.config import Config
type Measurer = Callable[[Path], ToolResult]

MEASURE_ENV: Final = "AGENT_PRACTICE_SPRAWL_SCORECARD_MEASURE"
MEASURE_TIMEOUT: Final = 1800.0
BASELINE_PATH: Final = f"{STATE}/baseline.json"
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
    return row | measurement_fields(data)
