"""The ``agent-practice-sprawl perf`` command and the measuring step of ``accept perf``."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import baseline_text, load_baseline
from agent_practice_sprawl.perf.budgets import (
    PERF_SECTION,
    measure_perf,
    orphan_findings,
    ratchet_perf,
)
from agent_practice_sprawl.records import Measurement

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config import Config

EXIT_OK: Final = 0
EXIT_REGRESSION: Final = 1


class PerfError(Exception):
    """A usage or tool problem; ``main`` prints it as one line and exits 2."""


def perf_measurement(root: Path, cfg: Config, identities: Sequence[str]) -> Measurement:
    """Run the budgets that own the requested identities."""
    owners = [
        b
        for b in cfg.perf
        if any(
            ident == b.name or ident.startswith(f"{b.name}.") for ident in identities
        )
    ]
    run = measure_perf(root, owners, {})
    if run.unavailable:
        named = ", ".join(f"{n} ({why})" for n, why in sorted(run.unavailable.items()))
        raise PerfError(f"perf budget unavailable: {named}")
    return Measurement({}, {PERF_SECTION: run.values}, {}, {}, {}, {})


def run_perf(
    root: Path,
    cfg: Config,
    named: str | None,
    *,
    update: bool,
    save: Callable[[Path, Baseline], None],
    state_root: Path | None = None,
) -> int:
    """Run the ``[[perf]]`` budgets, ratchet them when ``update``, and print the result."""
    cfg_root = root if state_root is None else state_root
    budgets = [b for b in cfg.perf if named in (None, b.name)]
    if not budgets:
        raise PerfError(
            f"no [[perf]] budget {named}" if named else "no [[perf]] budgets"
        )
    loaded = load_baseline(cfg_root)
    run = measure_perf(root, budgets, loaded.sections.get(PERF_SECTION, {}))
    if update:
        new = ratchet_perf(loaded, run.values)
        if baseline_text(new) != baseline_text(loaded):
            save(cfg_root, new)
    section = loaded.sections.get(PERF_SECTION, {})
    for ident, shown in sorted(run.seeded.items()):
        sys.stdout.write(f"seeded {ident} at {shown}\n")
    for finding in [*run.findings, *orphan_findings(cfg.perf, section)]:
        sys.stdout.write(
            f"{finding.severity.upper()} perf {finding.identity}: {finding.detail}\n"
        )
    for name, why in sorted(run.unavailable.items()):
        sys.stdout.write(f"perf {name}: tool unavailable: {why}\n")
    blocking = cfg.mode == "enforce" and any(f.severity == "fail" for f in run.findings)
    return EXIT_REGRESSION if blocking or run.unavailable else EXIT_OK
