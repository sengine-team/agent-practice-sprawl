"""Measure a repo: module lines, large files and every source's sections."""

from __future__ import annotations

import time
from collections import defaultdict
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.checks.registry import REGISTRY, selected_sources
from agent_practice_sprawl.checks.runner import run_sources
from agent_practice_sprawl.checks.unparsed import UNPARSED_PATHS
from agent_practice_sprawl.files import (
    left_out_notes,
    listed_files,
    matches,
    tracked_files,
)
from agent_practice_sprawl.lines import (
    count_lines,
    folders_above_limit,
    large_files,
    module_lines,
    module_of,
    module_of_test,
)
from agent_practice_sprawl.names import STATE
from agent_practice_sprawl.readers.functions import (
    MODULE_SCOPE,
    function_id,
    function_ids,
)
from agent_practice_sprawl.readers.graph import EDGE_IMPORTERS
from agent_practice_sprawl.records import Measurement, WideFolder
from agent_practice_sprawl.scope import trivial_inits
from agent_practice_sprawl.smells import (
    COMBINED,
    PRESENT_KEY,
    PRODUCERS,
    combine_smells,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.checks.model import Source
    from agent_practice_sprawl.config import Config

DEFAULT_BUDGET_S: Final = 20.0
LEFT_OUT_NOTES: Final = "left-out-notes"
PRUNE_SOURCES: Final = tuple(
    source for source in REGISTRY if source.name != "repo-checks"
)


def measure(
    root: Path,
    cfg: Config,
    full: bool = False,
    *,
    budget_s: float = DEFAULT_BUDGET_S,
    registry: Sequence[Source] | None = None,
    baseline: Baseline | None = None,
    state_root: Path | None = None,
) -> Measurement:
    """Measure ``root``. Fills ``SharedInputs`` once, then runs the sources.

    ``sections_by_source`` names every source that ran, with the sections it
    owns minus those it skipped. Sections of sources that did not run, and
    skipped sections, are absent, so they are not judged. ``runtimes`` holds
    seconds per source, plus ``lines`` for the line counting done here.
    ``baseline`` is the loaded baseline (None before ``init``), which ``scope``
    reads to hold values until a signal fires.

    When any smell producer is selected, their counts are combined into the
    ``smell-<id>`` sections listed under ``smells`` (see ``smells_combine``).
    """
    listed = listed_files(root)
    shared = SharedInputs(
        files=tracked_files(root, cfg, listed=listed),
        test_files=tracked_files(root, cfg, include_tests=True, listed=listed),
        baseline=baseline,
        state_root=state_root,
    )
    sources = REGISTRY if registry is None else registry
    lines_started = time.monotonic()
    lines = count_lines(root, shared.files)
    test_lines = count_lines(root, shared.test_files)
    lines_s = time.monotonic() - lines_started
    run = run_sources(root, cfg, full, budget_s, shared=shared, registry=sources)
    counts, extra, unavailable, runtimes, skipped = run
    selected = selected_sources(sources, full)
    by_source = _measured_sections(selected, skipped)
    cat = shared.catalogue or {}
    if any(source.name in PRODUCERS for source in selected):
        ok = {source.name for source in selected} - set(unavailable)
        smells = combine_smells(cat, shared.smells, ok)
        counts.update(smells)
        by_source[COMBINED] = list(smells)
        extra[PRESENT_KEY] = _smell_places(shared)
    if notes := left_out_notes(listed, cfg):
        extra[LEFT_OUT_NOTES] = notes
    if registry is None:
        extra.update(_coverage(cfg, shared, lines, test_lines, unavailable))
    return Measurement(
        module_lines=module_lines(cfg, lines, test_lines),
        module_source_lines=module_lines(cfg, lines),
        counts=counts,
        extra=extra,
        large_files=large_files(lines, cfg.warn_lines),
        large_test_files=large_files(
            {
                path: n
                for path, n in test_lines.items()
                if not matches(path, (*cfg.generated, *cfg.vendor))
            },
            cfg.test_warn_lines,
        ),
        unavailable=unavailable,
        sections_by_source=by_source,
        runtimes={**runtimes, "lines": lines_s},
        full_only=[s.name for s in selected if s.cost == "full"],
        smell_fixes={smell.id: smell.fix for smell in cat.values()},
        function_metrics=_function_metrics(shared),
        module_source_exts=_module_exts(cfg, shared.files),
        wide_folders=_wide_folders(root, cfg, shared),
    )


def _measured_sections(
    selected: Sequence[Source], skipped: dict[str, list[str]]
) -> dict[str, list[str]]:
    return {
        source.name: [
            s for s in source.sections if s not in skipped.get(source.name, [])
        ]
        for source in selected
    }


def _coverage(
    cfg: Config,
    shared: SharedInputs,
    lines: dict[str, int],
    test_lines: dict[str, int],
    unavailable: dict[str, str],
) -> dict[str, object]:
    """Report file and test coverage only for the standard source registry."""
    extra: dict[str, object] = {}
    extra["source_files"] = len(lines)
    extra["test_lines"] = sum(test_lines.values())
    extra["claimed_test_lines"] = sum(
        n
        for path, n in test_lines.items()
        if module_of_test(cfg, path) not in (None, "tests", "unassigned")
    )
    if (
        not {"graph", "repo-checks", "astgrep"}.intersection(unavailable)
        and shared.shell_graph is not None
    ):
        covered = shared.graphed | shared.shell_graph
        covered.update(e.importer for e in shared.structural_edges)
        covered.update(e.imported for e in shared.structural_edges)
        extra["graph_files"] = len(
            (covered & set(lines)) - set(shared.unpackaged) - shared.shell_gaps
        )
    return extra


def _wide_folders(root: Path, cfg: Config, shared: SharedInputs) -> list[WideFolder]:
    found: list[WideFolder] = []
    inputs: tuple[tuple[Literal["source", "test"], list[str], int], ...] = (
        ("source", shared.files, cfg.folder_warn_files),
        ("test", shared.test_files, cfg.test_folder_warn_files),
    )
    for kind, paths, limit in inputs:
        if not limit:
            continue
        kept = [
            path
            for path in paths
            if not path.startswith(f"{STATE}/")
            and not (kind == "test" and matches(path, (*cfg.generated, *cfg.vendor)))
        ]
        counts = folders_above_limit(set(kept) - trivial_inits(root, kept), limit)
        found.extend(
            WideFolder(folder=folder, kind=kind, files=count, limit=limit)
            for folder, count in counts.items()
        )
    return sorted(found, key=lambda row: (row["folder"], row["kind"]))


def _smell_places(shared: SharedInputs) -> list[str]:
    """Every file's ``<module>`` identity and every bare function identity."""
    places = {f"{p}{ID_SEP}{MODULE_SCOPE}" for p in [*shared.files, *shared.test_files]}
    places.update(function_id(metric) for metric in shared.functions or [])
    return sorted(places)


def _function_metrics(shared: SharedInputs) -> dict[str, tuple[int, int]]:
    return {
        ident: (fm.ccn, fm.nloc) for ident, fm in function_ids(shared.functions or [])
    }


def _module_exts(cfg: Config, files: Sequence[str]) -> dict[str, list[str]]:
    by_mod: dict[str, set[str]] = defaultdict(set)
    for path in files:
        if matches(path, (*cfg.generated, *cfg.vendor)):
            continue
        if suffix := PurePosixPath(path).suffix.lower():
            by_mod[module_of(cfg, path)].add(suffix)
    return {name: sorted(suffixes) for name, suffixes in by_mod.items()}


def measurement_to_json(m: Measurement) -> dict[str, object]:
    """Return a JSON-ready dict of the measurement, without the long lists of
    smell places and edge importers."""
    hidden = {PRESENT_KEY, EDGE_IMPORTERS, UNPARSED_PATHS}
    return {
        "module_lines": m.module_lines,
        "module_source_lines": m.module_source_lines,
        "counts": m.counts,
        "extra": {key: value for key, value in m.extra.items() if key not in hidden},
        "large_files": m.large_files,
        "large_test_files": m.large_test_files,
        "wide_folders": m.wide_folders,
        "unavailable": m.unavailable,
        "sections_by_source": m.sections_by_source,
        "runtimes": {name: round(s, 3) for name, s in m.runtimes.items()},
    }
