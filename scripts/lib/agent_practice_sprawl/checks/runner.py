"""Run the sources in parallel threads.

Every tool call in a source's thread is capped by the source's time slice
through ``tool_deadline``, so a source that runs out of time stops its tools.
"""

from __future__ import annotations

import concurrent.futures
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.checks.model import SharedInputs, Source
from agent_practice_sprawl.checks.registry import REGISTRY, selected_sources
from agent_practice_sprawl.files import tracked_files
from agent_practice_sprawl.readers.astgrep import ASTGREP_TIMEOUT
from agent_practice_sprawl.readers.graph import GRAPH_TIMEOUT
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.readers.tools import tool_deadline
from agent_practice_sprawl.records import SourceResult, SourceRun
from agent_practice_sprawl.smells import CATALOGUE_PATH, load_catalogue

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.baseline import Counts
    from agent_practice_sprawl.config import Config

SLICE_SHARE: Final = 0.8
# A tool stopped by the slice ends at the deadline. One that times out on its own ends earlier.
_SLICE_EARLY: Final = 0.05


@dataclass
class _Finished:
    """Set when a source's thread ends. ``ok`` means it returned a SourceResult."""

    event: threading.Event = field(default_factory=threading.Event)
    ok: bool = False
    ended: float | None = None


def _run_in_slice(
    source: Source,
    finished: Mapping[str, _Finished],
    deadlines: Mapping[str, float],
    args: tuple[Path, Config, SharedInputs],
) -> SourceResult | ToolResult:
    """Wait for the producers, then run the source with its tools capped."""
    mine = finished[source.name]
    deadline = deadlines[source.name]
    try:
        for producer in source.requires:
            done = finished.get(producer)
            cutoff = min(deadline, deadlines.get(producer, deadline))
            left = max(0.0, cutoff - time.monotonic())
            if done is None or not done.event.wait(left) or not done.ok:
                return failed(f"needs {producer}")
        with tool_deadline(deadline):
            result = source.run(*args)
        mine.ok = isinstance(result, SourceResult) and time.monotonic() <= deadline
        return result
    finally:
        mine.ended = time.monotonic()
        mine.event.set()


def _outcome(
    future: concurrent.futures.Future[SourceResult | ToolResult],
) -> SourceResult | str:
    """Return the result, or the reason the source is unavailable."""
    try:
        result = future.result()
    except Exception as error:  # a broken source must never crash check (Ruling H)
        return f"error: {type(error).__name__}: {error}"
    if isinstance(result, ToolResult):
        return result.error or "failed"
    return result


def _merge(
    source: Source,
    outcome: SourceResult,
    counts: Counts,
    extra: dict[str, object],
    skipped: dict[str, list[str]],
) -> None:
    """Fold one source's result into the run's counts, extras and skipped."""
    if outcome.skipped:
        skipped[source.name] = [s for s in source.sections if s in outcome.skipped]
    for section in source.sections:
        if section not in outcome.skipped:
            counts.setdefault(section, {})
    for section, ids in outcome.counts.items():
        counts.setdefault(section, {}).update(ids)
    extra.update(outcome.extra)


def _slice_timeout(outcome: str, ended: float | None, deadline: float) -> str:
    """Return ``timeout`` when the slice stopped the source, else ``outcome``.

    ``wait`` can return after the source's tool has already reported the cutoff,
    so the future is done and the raw ``timeout after …`` text would otherwise
    replace the canonical reason.
    """
    cutoff = "timeout after " in outcome or outcome.endswith(
        "no time left in the source's slice"
    )
    if cutoff and ended is not None and ended + _SLICE_EARLY >= deadline:
        return "timeout"
    return outcome


def _run_in_slices(
    chosen: Sequence[Source],
    deadlines: Mapping[str, float],
    finished: Mapping[str, _Finished],
    args: tuple[Path, Config, SharedInputs],
) -> dict[str, concurrent.futures.Future[SourceResult | ToolResult]]:
    pool = concurrent.futures.ThreadPoolExecutor(
        max_workers=len(chosen), thread_name_prefix="agent-practice-sprawl-source"
    )
    try:
        futures = {
            s.name: pool.submit(_run_in_slice, s, finished, deadlines, args)
            for s in chosen
        }
        timed_out: set[concurrent.futures.Future[SourceResult | ToolResult]] = set()
        for cutoff in sorted(set(deadlines.values())):
            group = [
                futures[name] for name, limit in deadlines.items() if limit == cutoff
            ]
            left = max(0.0, cutoff - time.monotonic())
            timed_out.update(concurrent.futures.wait(group, timeout=left).not_done)
        return {
            name: future for name, future in futures.items() if future not in timed_out
        }
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _deadlines(
    chosen: Sequence[Source], cfg: Config, started: float, deadline: float
) -> dict[str, float]:
    """Give graph and its readers, and reuse, any longer deadline the config sets."""
    graph_timeout = cfg.graph_timeout_seconds or GRAPH_TIMEOUT
    graph_deadline = deadline + max(0, graph_timeout - GRAPH_TIMEOUT)
    deadlines = {
        s.name: graph_deadline
        if s.name == "graph" or "graph" in s.requires
        else deadline
        for s in chosen
    }
    if "reuse" in deadlines and cfg.reuse.timeout_seconds is not None:
        deadlines["reuse"] = max(deadline, started + cfg.reuse.timeout_seconds)
    return deadlines


def run_sources(
    root: Path,
    cfg: Config,
    full: bool,
    budget_s: float,
    *,
    shared: SharedInputs | None = None,
    registry: Sequence[Source] | None = None,
) -> SourceRun:
    """Run sources in parallel, giving each 80% of the budget including waits.

    Add any increase in the graph tool timeout to the graph and its readers.
    Record wall time up to the deadline for timed-out sources. Load the smell
    catalogue first so an invalid ``[smells]`` table raises ``ConfigError`` here.
    """
    chosen = selected_sources(REGISTRY if registry is None else registry, full)
    if shared is None:
        shared = SharedInputs(
            files=tracked_files(root, cfg),
            test_files=tracked_files(root, cfg, include_tests=True),
        )
    if shared.catalogue is None:
        shared.catalogue = load_catalogue(CATALOGUE_PATH, cfg)
    counts: Counts = {}
    extra: dict[str, object] = {}
    unavailable: dict[str, str] = {}
    runtimes: dict[str, float] = {}
    skipped: dict[str, list[str]] = {}
    if not chosen:
        return SourceRun(counts, extra, unavailable, runtimes, skipped)
    started = time.monotonic()
    slice_s = budget_s * SLICE_SHARE
    shared.astgrep_timeout = max(ASTGREP_TIMEOUT, slice_s)
    deadline = started + slice_s
    deadlines = _deadlines(chosen, cfg, started, deadline)
    finished = {s.name: _Finished() for s in chosen}
    completed = _run_in_slices(chosen, deadlines, finished, (root, cfg, shared))
    for source in chosen:
        future = completed.get(source.name)
        deadline = deadlines[source.name]
        if future is None:
            runtimes[source.name] = deadline - started
            unavailable[source.name] = "timeout"
            continue
        runtimes[source.name] = (finished[source.name].ended or deadline) - started
        outcome = _outcome(future)
        if isinstance(outcome, str):
            unavailable[source.name] = _slice_timeout(
                outcome, finished[source.name].ended, deadline
            )
            continue
        _merge(source, outcome, counts, extra, skipped)
    return SourceRun(counts, extra, unavailable, runtimes, skipped)
