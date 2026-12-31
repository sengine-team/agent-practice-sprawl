"""Sources that judge how modules are shaped: scope, history, architecture, cycles and size."""

from __future__ import annotations

import datetime
from collections import Counter
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.checks.model import Outcome, SharedInputs, Source, not_exempt
from agent_practice_sprawl.cycles import (
    CYCLE_NOTES,
    CYCLE_PATHS,
    MODULE_CYCLES,
    module_cycles,
)
from agent_practice_sprawl.edgecheck import cpp_edges
from agent_practice_sprawl.inspect.arch_history import (
    HISTORY_NOTE_KEY,
    HISTORY_SECTIONS,
    HISTORY_SKIPPED,
    history_counts,
)
from agent_practice_sprawl.inspect.architecture import (
    ARCH_SECTIONS,
    LITERAL_SECTIONS,
    STRUCTURE_SECTIONS,
    VERSION_PAIR,
)
from agent_practice_sprawl.inspect.leftovers import ArchInputs, leftover_counts
from agent_practice_sprawl.inspect.literals import literal_counts
from agent_practice_sprawl.inspect.passthrough_files import passthroughs
from agent_practice_sprawl.inspect.structure import structure_counts
from agent_practice_sprawl.modshape.cohesion import (
    COHESION_GROUPS,
    MODULE_COHESION,
    module_cohesion,
)
from agent_practice_sprawl.modshape.fan import FAN_IN, FAN_OUT, module_fan
from agent_practice_sprawl.modshape.file_links import repo_text
from agent_practice_sprawl.modshape.folders import FOLDER_SPRAWL, folder_sprawl
from agent_practice_sprawl.modshape.shallow import (
    MODULE_SHALLOW,
    SHALLOW_REASONS,
    Scan,
    module_shallow,
)
from agent_practice_sprawl.modshape.weight import MODULE_WEIGHT, module_weight
from agent_practice_sprawl.readers.astgrep import SURFACE_PREFIX
from agent_practice_sprawl.readers.capabilities import (
    CapabilityTableError,
    load_capabilities,
)
from agent_practice_sprawl.readers.graph import FileEdge
from agent_practice_sprawl.readers.history import cochange_pairs, commit_file_sets
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.records import SourceResult
from agent_practice_sprawl.scope import (
    COCHANGE_NOTE_KEY,
    COCHANGE_SECTION,
    COCHANGE_SKIPPED,
    SCOPE_SECTIONS,
    ScopeInputs,
    cochange_counts,
    scope_counts,
)

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Config


def scope_source(root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """The five module scope sections, from the matches and the import graph."""
    try:
        table = load_capabilities()
    except CapabilityTableError as error:
        return failed(f"capability table: {error}")
    inputs = ScopeInputs(
        files=shared.files,
        edges=shared.edges,
        matches=shared.matches,
        capability_table=table,
        baseline=shared.baseline,
        unpackaged=shared.unpackaged,
        root=root,
    )
    counts, extra = scope_counts(cfg, inputs)
    return SourceResult(counts=counts, extra=extra)


def history_source(root: Path, _cfg: Config, shared: SharedInputs) -> Outcome:
    """Read the commit file sets once; ``cochange`` and ``arch-history`` reuse them."""
    shared.commits = commit_file_sets(root)
    return SourceResult()


def arch_history_source(_root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Sections ``arch-unstable-interface``, ``arch-crossing`` and ``arch-divergent``.

    Skipped, with a note, when ``shared.commits`` is None (plan 3's rule).
    """
    if shared.commits is None:
        return SourceResult(
            extra={HISTORY_NOTE_KEY: HISTORY_SKIPPED},
            skipped=HISTORY_SECTIONS,
        )
    counts = history_counts(shared.commits, shared.edges, not_exempt(shared.files, cfg))
    return SourceResult(counts=counts)


def cochange_source(_root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Section ``module-cochange``: source files in two modules that change together.

    Without usable history (shallow clone, under 20 commits, git failing) the
    section is skipped (Ruling W): not judged, so stored pairs stay, and
    ``extra[COCHANGE_NOTE_KEY]`` says why. The source is not unavailable.
    """
    commits = shared.commits
    if commits is None:
        return SourceResult(
            extra={COCHANGE_NOTE_KEY: COCHANGE_SKIPPED},
            skipped=(COCHANGE_SECTION,),
        )
    pairs = cochange_pairs(commits, cfg)
    counts, extra = cochange_counts(pairs, shared.files, cfg)
    return SourceResult(counts=counts, extra=extra)


def architecture_source(root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Sections ``arch-version-pair``, ``arch-dead-shim`` and ``arch-shim``.

    Reads the ast-grep scan and the import graph; generated and vendored
    files are left out. The v2 pairs' first-seen dates come from the baseline.
    """
    baseline = shared.baseline
    seen = {} if baseline is None else baseline.first_seen.get(VERSION_PAIR, {})
    inputs = ArchInputs(
        files=not_exempt(shared.files, cfg),
        edges=shared.edges,
        matches=shared.matches,
        graphed=shared.graphed,
        tests=shared.test_files,
    )
    found = leftover_counts(root, inputs, seen, datetime.date.today())
    if isinstance(found, ToolResult):
        return found
    counts, extra = found
    return SourceResult(counts=counts, extra=extra)


def structure_source(_root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Sections ``arch-single-impl``, ``arch-passthrough`` and ``arch-middle-man``.

    Reads the ast-grep scan and the lizard function list.
    """
    counts = structure_counts(shared.matches, shared.functions, cfg, set(shared.files))
    return SourceResult(counts=counts)


def literals_source(_root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Section ``arch-repeated-literal``, from the ast-grep scan of source files."""
    files = set(not_exempt(shared.files, cfg))
    return SourceResult(counts=literal_counts(shared.matches, cfg, files))


def module_cycles_source(_root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Section ``module-cycles``, from the shared import graph; see ``cycles.check``."""
    files = set(shared.files)
    cpp = cpp_edges(_root, cfg, shared.matches)
    shared.structural_edges.extend(
        FileEdge(e.src_file, e.dst)
        for e in cpp
        if e.src_file in files and e.dst in files
    )
    found = module_cycles(cfg, shared.all_edges)
    extra: dict[str, object] = {CYCLE_PATHS: found.paths} if found.paths else {}
    if found.notes:
        extra[CYCLE_NOTES] = list(found.notes)
    return SourceResult(counts={MODULE_CYCLES: found.counts}, extra=extra)


def module_fan_source(_root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Sections ``module-fan-in`` and ``module-fan-out``; see ``modshape.fan``."""
    found = module_fan(cfg, shared.all_edges, set(shared.test_files))
    return SourceResult(
        counts={FAN_IN: found.fan_in, FAN_OUT: found.fan_out}, extra=found.extra()
    )


def module_cohesion_source(root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Section ``module-cohesion``, over graphed files; see ``modshape.cohesion``."""
    edges = shared.all_edges
    files = shared.graphed | {e.importer for e in edges} | {e.imported for e in edges}
    found = module_cohesion(
        cfg, files, edges, set(shared.test_files), lambda path: repo_text(root, path)
    )
    extra: dict[str, object] = {COHESION_GROUPS: found.groups} if found.groups else {}
    return SourceResult(counts={MODULE_COHESION: found.counts}, extra=extra)


def module_shallow_source(_root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Section ``module-shallow``; see ``modshape.shallow``."""
    matches, funcs = shared.matches, shared.functions
    file_set = set(shared.files)
    own = [m for m in matches if m.path in file_set]
    public = Counter(m.path for m in own if m.rule.startswith(SURFACE_PREFIX))
    scan = Scan(funcs, public, passthroughs(own, funcs))
    found = module_shallow(cfg, scan, shared.edges, set(shared.test_files))
    extra: dict[str, object] = {SHALLOW_REASONS: found.reasons} if found.reasons else {}
    return SourceResult(counts={MODULE_SHALLOW: found.counts}, extra=extra)


def folder_sprawl_source(
    root: Path, cfg: Config, _shared: SharedInputs
) -> SourceResult:
    return SourceResult(counts={FOLDER_SPRAWL: folder_sprawl(root, cfg)})


def module_weight_source(root: Path, cfg: Config, shared: SharedInputs) -> SourceResult:
    counts = module_weight(root, cfg, shared.functions, shared.files, shared.test_files)
    return SourceResult(counts={MODULE_WEIGHT: counts})


DESIGN_SOURCES: Final = (
    Source("scope", "fast", scope_source, SCOPE_SECTIONS, ("astgrep", "graph")),
    Source("history", "full", history_source),
    Source("cochange", "full", cochange_source, (COCHANGE_SECTION,), ("history",)),
    Source(
        "arch-history",
        "full",
        arch_history_source,
        HISTORY_SECTIONS,
        ("history", "graph"),
    ),
    Source(
        "architecture", "fast", architecture_source, ARCH_SECTIONS, ("astgrep", "graph")
    ),
    Source(
        "structure", "fast", structure_source, STRUCTURE_SECTIONS, ("astgrep", "lizard")
    ),
    Source("literals", "fast", literals_source, LITERAL_SECTIONS, ("astgrep",)),
    Source(
        "module-cycles",
        "fast",
        module_cycles_source,
        (MODULE_CYCLES,),
        ("graph", "repo-checks", "astgrep"),
    ),
    Source(
        "module-fan",
        "fast",
        module_fan_source,
        (FAN_IN, FAN_OUT),
        ("graph", "module-cycles"),
    ),
    Source(
        "module-cohesion",
        "fast",
        module_cohesion_source,
        (MODULE_COHESION,),
        ("graph", "module-cycles"),
    ),
    Source(
        "module-shallow",
        "fast",
        module_shallow_source,
        (MODULE_SHALLOW,),
        ("astgrep", "lizard", "graph"),
    ),
    Source(
        "module-weight", "fast", module_weight_source, (MODULE_WEIGHT,), ("lizard",)
    ),
    Source("folder-sprawl", "fast", folder_sprawl_source, (FOLDER_SPRAWL,)),
)
