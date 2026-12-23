"""Sources: each one measures something and fills ratcheted sections.

Sources run in parallel threads. A source may store what it computed in
``SharedInputs`` so other sources reuse it. Each source writes only its own
field: ``lizard`` writes ``functions`` and ``graph`` writes ``edges``. No two
threads write the same field, so no lock is needed.

A source that reads a shared field names its producer in ``requires``. It
then starts its own work only after the producer has finished well. If the
producer failed, timed out or was not selected, the reader is unavailable
with the reason ``needs <producer>``. A field read without ``requires`` may
still be ``None``.

Every tool call in a source's thread is capped by the source's time slice
through ``tool_deadline``, so a source that runs out of time stops its tools.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.adrfront import parse_front_matter
from agent_practice_sprawl.adrlint import ADR_DIR
from agent_practice_sprawl.adrtrace import EDITS_KEY as ADR_EDITS
from agent_practice_sprawl.adrtrace import NOTE_KEY as ADR_NOTE
from agent_practice_sprawl.adrtrace import SECTION as ADR_TRACE
from agent_practice_sprawl.adrtrace import (
    TraceRecord,
    governing_note,
    trace_counts,
    unenforced_edits,
)
from agent_practice_sprawl.adrtrace_ids import IdIndex, rule_ids
from agent_practice_sprawl.apibreaks import api_breaks
from agent_practice_sprawl.arch_history import (
    HISTORY_NOTE_KEY,
    HISTORY_SECTIONS,
    HISTORY_SKIPPED,
    history_counts,
)
from agent_practice_sprawl.architecture import (
    DEAD_SHIM,
    LITERAL_SECTIONS,
    STRUCTURE_SECTIONS,
    VERSION_PAIR,
)
from agent_practice_sprawl.architecture import SECTIONS as ARCH_SECTIONS
from agent_practice_sprawl.astgrep import (
    ASTGREP_TIMEOUT,
    SGCONFIG,
    SURFACE_PREFIX,
    CapabilityTableError,
    load_capabilities,
    run_astgrep,
)
from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.contracts.check import NOTE_KEY as CONTRACT_NOTE_KEY
from agent_practice_sprawl.contracts.check import SECTION as CONTRACT_DRIFT
from agent_practice_sprawl.contracts.check import contract_drift
from agent_practice_sprawl.contracts.schemas import SECTION as SCHEMA_COEXISTENCE
from agent_practice_sprawl.contracts.schemas import coexistence, shapes
from agent_practice_sprawl.cycles.check import NOTES_KEY as CYCLE_NOTES
from agent_practice_sprawl.cycles.check import PATHS_KEY as CYCLE_PATHS
from agent_practice_sprawl.cycles.check import SECTION as MODULE_CYCLES
from agent_practice_sprawl.cycles.check import module_cycles
from agent_practice_sprawl.deadcode import dead_code
from agent_practice_sprawl.duplication import run_jscpd
from agent_practice_sprawl.edgecheck.check import (
    boundaries_source,
    charters_source,
    rust_source,
)
from agent_practice_sprawl.edgecheck.edges import cpp_edges
from agent_practice_sprawl.edgecheck.findings import EDGE_SECTION, EDGE_SECTION_FULL
from agent_practice_sprawl.exceptions import SECTION as EXCEPTION_SECTION
from agent_practice_sprawl.exceptions import exception_counts
from agent_practice_sprawl.files import listed_files, tracked_files
from agent_practice_sprawl.files import matches as glob_matches
from agent_practice_sprawl.functions import function_ids, run_lizard
from agent_practice_sprawl.gitcalls import merge_base as git_merge_base
from agent_practice_sprawl.gitcalls import run_git
from agent_practice_sprawl.graph import (
    EDGE_IMPORTERS,
    GRAPH_NOTES,
    GRAPH_TIMEOUT,
    FileEdge,
    graph_python_files,
    module_edges,
    python_file_edges,
    python_packages,
    ts_file_edges,
    ts_read_files,
)
from agent_practice_sprawl.history import cochange_pairs, commit_file_sets
from agent_practice_sprawl.leftovers import ArchInputs, leftover_counts
from agent_practice_sprawl.literals import literal_counts
from agent_practice_sprawl.modshape.cohesion import GROUPS_KEY as COHESION_GROUPS
from agent_practice_sprawl.modshape.cohesion import SECTION as MODULE_COHESION
from agent_practice_sprawl.modshape.cohesion import module_cohesion, repo_text
from agent_practice_sprawl.modshape.fan import FAN_IN, FAN_OUT, module_fan
from agent_practice_sprawl.modshape.folder_sprawl import SECTION as FOLDER_SPRAWL
from agent_practice_sprawl.modshape.folder_sprawl import folder_sprawl
from agent_practice_sprawl.modshape.shallow import REASONS_KEY as SHALLOW_REASONS
from agent_practice_sprawl.modshape.shallow import SECTION as MODULE_SHALLOW
from agent_practice_sprawl.modshape.shallow import Scan, module_shallow
from agent_practice_sprawl.modshape.weight import SECTION as MODULE_WEIGHT
from agent_practice_sprawl.modshape.weight import module_weight
from agent_practice_sprawl.passthroughs import passthroughs
from agent_practice_sprawl.privacy.access import SECTION as PRIVATE_ACCESS
from agent_practice_sprawl.privacy.access import private_access
from agent_practice_sprawl.privacy.deprecations import SECTIONS as DEPRECATIONS
from agent_practice_sprawl.privacy.deprecations import deprecation_counts
from agent_practice_sprawl.records import SourceResult, SourceRun
from agent_practice_sprawl.repo_checks import (
    HYGIENE_NOTE_KEY,
    hygiene_check,
    rejected_present,
    run_boundaries,
)
from agent_practice_sprawl.reuse.registry import reuse_sources
from agent_practice_sprawl.rulegen.cli import native_source
from agent_practice_sprawl.scope_measure import (
    CAPABILITY_SECTION,
    COCHANGE_NOTE_KEY,
    COCHANGE_SECTION,
    COCHANGE_SKIPPED,
    SCOPE_SECTIONS,
    ScopeInputs,
    cochange_counts,
    scope_counts,
)
from agent_practice_sprawl.shscan import (
    UNRESOLVED_KEY,
    scan_shell,
    shell_files,
    source_edges,
    unresolved_sources,
)
from agent_practice_sprawl.smells import (
    CATALOGUE_PATH,
    SECTION_PREFIX,
    load_catalogue,
    smell_of,
)
from agent_practice_sprawl.smells_astgrep import astgrep_smells
from agent_practice_sprawl.smells_combine import (
    ASTGREP_SOURCE,
    FUNCTIONS_SOURCE,
    PYTHON_SOURCE,
    TS_SOURCE,
)
from agent_practice_sprawl.smells_common import function_smells
from agent_practice_sprawl.smells_python import UnparsedFiles, python_smells
from agent_practice_sprawl.smells_ts import ts_smells
from agent_practice_sprawl.structure import structure_counts
from agent_practice_sprawl.toolgates import (
    API_BREAK,
    API_NOTE_KEY,
    DEAD_CODE,
    DEAD_SECTIONS,
    GateOutput,
    gate_parts,
    merge_base,
)
from agent_practice_sprawl.tools import ToolResult, failed, tool_deadline
from agent_practice_sprawl.unparsed import (
    UNPARSED_NOTES,
    UNPARSED_PATHS,
    restore_unparsed,
)
from agent_practice_sprawl.writes.check import NOTES_KEY as WRITE_NOTES
from agent_practice_sprawl.writes.check import SECTIONS as WRITE_SECTIONS
from agent_practice_sprawl.writes.check import write_findings
from agent_practice_sprawl.writes.sites import write_sites
from agent_practice_sprawl.writes.toctou import SECTION as TOCTOU
from agent_practice_sprawl.writes.toctou import toctou_counts

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.astgrep import Match
    from agent_practice_sprawl.baseline import Baseline, Counts
    from agent_practice_sprawl.config import Config, Severity
    from agent_practice_sprawl.functions import FunctionMetric
    from agent_practice_sprawl.smells import Smell

Cost = Literal["fast", "full"]

SLICE_SHARE: Final = 0.8
# A tool stopped by the slice ends at the deadline. One that times out on its own ends earlier.
_SLICE_EARLY: Final = 0.05
BOUNDARY_TIMEOUT: Final = 15.0
FAIL_SECTIONS: Final = frozenset(
    {"functions", "clones", "edges", DEAD_SHIM, API_BREAK, DEAD_CODE, EXCEPTION_SECTION, CAPABILITY_SECTION}
)  # fmt: skip
ALL_IDS_PREFIX: Final = "all_ids:"
DECLARED_IMPORTS: Final = "declared-imports"
"""Extra key prefix. ``extra["all_ids:<section>"]`` lists every identity the
source saw, including those under the section's threshold. ``follow_moves``
uses it so an entry is not carried over while its identity still exists."""
UNPACKAGED_PYTHON: Final = "graph_unpackaged_python"
"""Extra key. The count of Python files whose imports the graph could not
read, because no Python package holds them. Present only when above 0."""


@dataclass
class SharedInputs:
    """Inputs several sources reuse, so nothing is computed twice."""

    files: list[str]
    test_files: list[str]
    functions: list[FunctionMetric] | None = None
    edges: list[FileEdge] | None = None
    shell_graph: set[str] | None = None
    shell_gaps: set[str] = field(default_factory=set[str])
    structural_edges: list[FileEdge] = field(default_factory=list[FileEdge])
    matches: list[Match] | None = None
    baseline: Baseline | None = None
    unpackaged: list[str] = field(default_factory=list)
    """Python files no package holds; ``graph_source`` fills it."""
    graphed: set[str] = field(default_factory=set[str])
    """The files the import graph read, so their importers are known:
    packaged Python files and TypeScript files under a tsconfig.
    ``graph_source`` fills it."""
    catalogue: dict[str, Smell] | None = None
    """The smell catalogue with the repo's overrides; ``run_sources`` loads it
    before any source starts."""
    commits: list[frozenset[str]] | None = None
    """Plan 3's commit file sets; ``history_source`` fills it. None when
    the history rule was not met."""
    smells: dict[str, Counts] = field(default_factory=dict[str, "Counts"])
    """Smell counts per producer. Each smell producer writes only the key of
    its own name; ``measure`` combines them (see ``smells_combine``)."""
    state_root: Path | None = None
    astgrep_timeout: float = ASTGREP_TIMEOUT


@dataclass(frozen=True)
class Source:
    """A named measurement.

    ``sections`` lists the sections the source owns. When the source fails,
    those sections are not judged and their baseline entries are kept.
    ``requires`` names the sources whose ``SharedInputs`` field it reads.
    """

    name: str
    cost: Cost
    run: Callable[[Path, Config, SharedInputs], SourceResult | ToolResult]
    sections: tuple[str, ...] = ()
    requires: tuple[str, ...] = ()


def lizard_source(
    root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``functions``: each function above the cyclomatic limit."""
    metrics = run_lizard(root, shared.files)
    if isinstance(metrics, ToolResult):
        return metrics
    shared.functions = metrics
    ids = function_ids(metrics)
    over = {ident: m.ccn for ident, m in ids if m.ccn > cfg.cyclomatic_limit}
    every = sorted(ident for ident, _m in ids)
    return SourceResult(
        counts={"functions": over}, extra={f"{ALL_IDS_PREFIX}functions": every}
    )


def jscpd_source(
    root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``clones``: copied lines per pair of files."""
    pairs = run_jscpd(root, shared.files, cfg.dup_min_lines)
    if isinstance(pairs, ToolResult):
        return pairs
    return SourceResult(counts={"clones": pairs}, extra={})


def graph_source(
    root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``edges``: each import that crosses modules, valued 1.

    If either the Python or the TypeScript graph fails, the whole source
    fails, so partial edges are never judged. Generated and vendored Python
    files are left out. The Python files no package holds go in
    ``shared.unpackaged``, and their count, minus ``[graph] loose`` files, in
    ``extra[UNPACKAGED_PYTHON]``. Notes about packages left out of the graph
    go in ``extra[GRAPH_NOTES]``, and each edge's importers in
    ``extra[EDGE_IMPORTERS]``.
    """
    found = python_packages(
        root, graph_python_files(shared.files, cfg), cfg.python_roots
    )
    py_edges = python_file_edges(root, cfg, found=found)
    if isinstance(py_edges, ToolResult):
        return py_edges
    ts_edges = ts_file_edges(root, cfg)
    if isinstance(ts_edges, ToolResult):
        return ts_edges
    edges = [*py_edges, *ts_edges]
    shared.edges = edges
    declared: set[str] = set()
    importers = module_edges(edges, cfg, declared=declared)
    ids = dict.fromkeys(sorted(importers), 1)
    shared.unpackaged = found.unpackaged()
    shared.graphed = set(found.held) | ts_read_files(root, shared.files)
    counted = [p for p in shared.unpackaged if not glob_matches(p, cfg.loose_python)]
    extra: dict[str, object] = {EDGE_IMPORTERS: importers} if importers else {}
    if declared:
        extra[DECLARED_IMPORTS] = sorted(declared)
    if counted:
        extra[UNPACKAGED_PYTHON] = len(counted)
    if found.notes:
        extra[GRAPH_NOTES] = list(found.notes)
    return SourceResult(counts={"edges": ids}, extra=extra)


def repo_checks_source(root: Path, cfg: Config, shared: SharedInputs) -> SourceResult:
    """Extras ``rejected``, ``boundaries``, ``hygiene`` and unresolved shell sources.

    A missing ``shfmt`` leaves the shell extra out; the boundary source
    already reports it as ``tool-unavailable`` where charters need it.

    Boundary commands run one after another with a 15 s cap each, so several
    slow ones can overrun the source's time slice.
    """
    hygiene = hygiene_check(root, cfg, state_root=shared.state_root)
    extra: dict[str, object] = {
        "rejected": rejected_present(root, cfg),
        "boundaries": run_boundaries(root, cfg, timeout=BOUNDARY_TIMEOUT),
        "hygiene": hygiene.failures,
    }
    if hygiene.note is not None:
        extra[HYGIENE_NOTE_KEY] = hygiene.note
    files = set(shared.files)
    scan = scan_shell(root, [p for p in shell_files(root) if p in files])
    if not isinstance(scan, ToolResult):
        shared.shell_graph = set(scan)
        shared.shell_gaps = {p for p, f in scan.items() if f.error or f.unresolved}
        shared.structural_edges.extend(
            FileEdge(a, b) for a, b in source_edges(scan) if a in files and b in files
        )
        if gaps := unresolved_sources(scan):
            extra[UNRESOLVED_KEY] = gaps
    return SourceResult(counts={}, extra=extra)


def exceptions_source(_root: Path, cfg: Config, _shared: SharedInputs) -> SourceResult:
    """Section ``exceptions``: each ``[[exception]]`` edge id, valued 1."""
    return SourceResult(*exception_counts(cfg))


def astgrep_source(
    root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Scan source and test files once with every rule; fills ``matches``.

    Generated and vendored files are not scanned. Owns no sections.
    """
    paths = [
        path
        for path in [*shared.files, *shared.test_files]
        if not glob_matches(path, cfg.generated) and not glob_matches(path, cfg.vendor)
    ]
    found = run_astgrep(root, paths, SGCONFIG, timeout=shared.astgrep_timeout)
    if isinstance(found, ToolResult):
        return found
    shared.matches = found
    return SourceResult(counts={}, extra={})


def scope_source(
    root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """The five module scope sections, from the matches and the import graph."""
    try:
        table = load_capabilities()
    except CapabilityTableError as error:
        return failed(f"capability table: {error}")
    inputs = ScopeInputs(
        files=shared.files,
        edges=shared.edges or [],
        matches=shared.matches or [],
        capability_table=table,
        baseline=shared.baseline,
        unpackaged=shared.unpackaged,
        root=root,
    )
    counts, extra = scope_counts(cfg, inputs)
    return SourceResult(counts=counts, extra=extra)


def history_source(
    root: Path, _cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Read the commit file sets once; ``cochange`` and ``arch-history`` reuse them."""
    shared.commits = commit_file_sets(root)
    return SourceResult(counts={}, extra={})


def arch_history_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Sections ``arch-unstable-interface``, ``arch-crossing`` and ``arch-divergent``.

    Skipped, with a note, when ``shared.commits`` is None (plan 3's rule).
    """
    if shared.commits is None:
        return SourceResult(
            counts={},
            extra={HISTORY_NOTE_KEY: HISTORY_SKIPPED},
            skipped=HISTORY_SECTIONS,
        )
    counts = history_counts(
        shared.commits, shared.edges or [], _not_exempt(shared.files, cfg)
    )
    return SourceResult(counts=counts, extra={})


def cochange_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``module-cochange``: source files in two modules that change together.

    Without usable history (shallow clone, under 20 commits, git failing) the
    section is skipped (Ruling W): not judged, so stored pairs stay, and
    ``extra[COCHANGE_NOTE_KEY]`` says why. The source is not unavailable.
    """
    commits = shared.commits
    if commits is None:
        return SourceResult(
            counts={},
            extra={COCHANGE_NOTE_KEY: COCHANGE_SKIPPED},
            skipped=(COCHANGE_SECTION,),
        )
    pairs = cochange_pairs(commits, cfg)
    counts, extra = cochange_counts(pairs, shared.files, cfg)
    return SourceResult(counts=counts, extra=extra)


def architecture_source(
    root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Sections ``arch-version-pair``, ``arch-dead-shim`` and ``arch-shim``.

    Reads the ast-grep scan and the import graph; generated and vendored
    files are left out. The v2 pairs' first-seen dates come from the baseline.
    """
    baseline = shared.baseline
    seen = {} if baseline is None else baseline.first_seen.get(VERSION_PAIR, {})
    inputs = ArchInputs(
        files=_not_exempt(shared.files, cfg),
        edges=shared.edges or [],
        matches=shared.matches or [],
        graphed=shared.graphed,
        tests=shared.test_files,
    )
    found = leftover_counts(root, inputs, seen, datetime.date.today())
    if isinstance(found, ToolResult):
        return found
    counts, extra = found
    return SourceResult(counts=counts, extra=extra)


def structure_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Sections ``arch-single-impl``, ``arch-passthrough`` and ``arch-middle-man``.

    Reads the ast-grep scan and the lizard function list.
    """
    counts = structure_counts(
        shared.matches or [], shared.functions or [], cfg, set(shared.files)
    )
    return SourceResult(counts=counts, extra={})


def literals_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``arch-repeated-literal``, from the ast-grep scan of source files."""
    files = set(_not_exempt(shared.files, cfg))
    return SourceResult(
        counts=literal_counts(shared.matches or [], cfg, files), extra={}
    )


def private_access_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``private-access``, from the ast-grep scan; see ``privacy.access``."""
    counts = private_access(
        shared.matches or [], cfg, _not_exempt(shared.files, cfg), shared.test_files
    )  # fmt: skip
    return SourceResult(counts={PRIVATE_ACCESS: counts}, extra={})


def schema_coexistence_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``schema-coexistence``, from the ast-grep scan; see ``contracts.schemas``."""
    found = shapes(shared.matches or [], set(shared.test_files))
    counts = coexistence(found, cfg.contracts.schema_sources)
    return SourceResult(counts={SCHEMA_COEXISTENCE: counts}, extra={})


def module_cycles_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``module-cycles``, from the shared import graph; see ``cycles.check``."""
    files = set(shared.files)
    cpp = cpp_edges(_root, cfg, shared.matches or [])
    shared.structural_edges.extend(
        FileEdge(e.src_file, e.dst)
        for e in cpp
        if e.src_file in files and e.dst in files
    )
    found = module_cycles(cfg, [*(shared.edges or []), *shared.structural_edges])
    extra: dict[str, object] = {CYCLE_PATHS: found.paths} if found.paths else {}
    if found.notes:
        extra[CYCLE_NOTES] = list(found.notes)
    return SourceResult(counts={MODULE_CYCLES: found.counts}, extra=extra)


def module_fan_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Sections ``module-fan-in`` and ``module-fan-out``; see ``modshape.fan``."""
    found = module_fan(
        cfg, [*(shared.edges or []), *shared.structural_edges], set(shared.test_files)
    )
    return SourceResult(
        counts={FAN_IN: found.fan_in, FAN_OUT: found.fan_out}, extra=found.extra()
    )


def module_cohesion_source(
    root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``module-cohesion``, over graphed files; see ``modshape.cohesion``."""
    edges = [*(shared.edges or []), *shared.structural_edges]
    files = shared.graphed | {e.importer for e in edges} | {e.imported for e in edges}
    found = module_cohesion(
        cfg, files, edges, set(shared.test_files), lambda path: repo_text(root, path)
    )
    extra: dict[str, object] = {COHESION_GROUPS: found.groups} if found.groups else {}
    return SourceResult(counts={MODULE_COHESION: found.counts}, extra=extra)


def module_shallow_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``module-shallow``; see ``modshape.shallow``."""
    matches, funcs = shared.matches or [], shared.functions or []
    own = [m for m in matches if m.path in set(shared.files)]
    public = Counter(m.path for m in own if m.rule.startswith(SURFACE_PREFIX))
    scan = Scan(funcs, public, passthroughs(own, funcs))
    found = module_shallow(cfg, scan, shared.edges or [], set(shared.test_files))
    extra: dict[str, object] = {SHALLOW_REASONS: found.reasons} if found.reasons else {}
    return SourceResult(counts={MODULE_SHALLOW: found.counts}, extra=extra)


def folder_sprawl_source(
    root: Path, cfg: Config, _shared: SharedInputs
) -> SourceResult:
    return SourceResult(counts={FOLDER_SPRAWL: folder_sprawl(root, cfg)}, extra={})


def module_weight_source(root: Path, cfg: Config, shared: SharedInputs) -> SourceResult:
    counts = module_weight(
        root, cfg, shared.functions or (), shared.files, shared.test_files
    )
    return SourceResult(counts={MODULE_WEIGHT: counts}, extra={})


def toctou_source(
    _root: Path, _cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``toctou``, from the ast-grep scan of source files; see ``writes.toctou``."""
    counts = toctou_counts(shared.matches or [], set(shared.test_files))
    return SourceResult(counts={TOCTOU: counts}, extra={})


def writes_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """``write-capability`` and ``write-ownership``; see ``writes.check``."""
    repo = [*shared.files, *shared.test_files]
    sites = write_sites(
        shared.matches or [], cfg.writes.sql_calls, repo, cfg.python_roots
    )
    found = write_findings(cfg, sites, repo, set(shared.test_files))
    extra: dict[str, object] = {WRITE_NOTES: list(found.notes)} if found.notes else {}
    return SourceResult(counts=found.counts, extra=extra)


def deprecations_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """``deprecated-callers`` and ``shim-without-deprecation``; see ``privacy.deprecations``."""
    files = _not_exempt(shared.files, cfg)
    counts = deprecation_counts(shared.matches or [], cfg, files, shared.test_files)
    return SourceResult(counts=counts, extra={})


def _gate_result(
    found: GateOutput | ToolResult, shared: SharedInputs
) -> SourceResult | ToolResult:
    if isinstance(found, ToolResult):
        return found
    counts, extra, skipped = gate_parts(found, shared.baseline)
    return SourceResult(counts=counts, extra=extra, skipped=skipped)


def api_break_source(
    root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``arch-api-break``: public API breaks against the merge-base."""
    return _gate_result(api_breaks(root, cfg), shared)


def contract_drift_source(
    root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``contract-drift``; see ``contracts.check``."""
    contracts = cfg.contracts
    wants_base = contracts.ts_packages or any(gen.inputs for gen in contracts.generated)
    base = merge_base(root) if wants_base else None
    found = contract_drift(
        root, contracts.ts_packages, contracts.cpp_libraries, base,
        contracts.generated, contracts.generated_timeout,
    )  # fmt: skip
    if isinstance(found, ToolResult):
        return found
    gate = GateOutput({CONTRACT_DRIFT: found.counts}, found.notes, found.carry)
    counts, extra, _ = gate_parts(gate, shared.baseline)
    for ident in found.restored:
        counts[CONTRACT_DRIFT].pop(ident, None)
    if (note := extra.pop(API_NOTE_KEY, None)) is not None:
        extra[CONTRACT_NOTE_KEY] = note
    return SourceResult(counts=counts, extra=extra)


def dead_code_source(
    root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Sections ``arch-dead-code`` and ``arch-unused-dependency``."""
    sources = _not_exempt(shared.files, cfg)
    return _gate_result(
        dead_code(root, sources, shared.test_files, vendor=cfg.vendor), shared
    )


def _exempt(path: str, cfg: Config) -> bool:
    """Generated and vendored files: no smell counts in them."""
    return glob_matches(path, cfg.generated) or glob_matches(path, cfg.vendor)


def _not_exempt(paths: Sequence[str], cfg: Config) -> list[str]:
    return [path for path in paths if not _exempt(path, cfg)]


def _catalogue(shared: SharedInputs) -> dict[str, Smell] | ToolResult:
    if shared.catalogue is None:
        return failed("smell catalogue not loaded")
    return shared.catalogue


def smells_python_source(
    root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Python smells from ruff, pydoclint and complexipy, over source and test files."""
    cat = _catalogue(shared)
    if isinstance(cat, ToolResult):
        return cat
    files = _not_exempt([*shared.files, *shared.test_files], cfg)
    skipped_files = UnparsedFiles()
    found = python_smells(
        root,
        files,
        cat,
        shared.functions or [],
        test_files=shared.test_files,
        unparsed=skipped_files,
    )
    if isinstance(found, ToolResult):
        return found
    restore_unparsed(found, skipped_files, shared.baseline, cat)
    shared.smells[PYTHON_SOURCE] = found
    notes = skipped_files.note_lines()
    extra: dict[str, object] = {}
    if notes:
        extra[UNPARSED_NOTES] = notes
    if skipped_files.by_tool:
        extra[UNPARSED_PATHS] = {
            tool: sorted(paths) for tool, paths in sorted(skipped_files.by_tool.items())
        }
    return SourceResult(counts={}, extra=extra)


def smells_astgrep_source(
    _root: Path, _cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Smells from the ``astgrep`` source's matches; ast-grep is not run again.

    That scan already leaves out generated and vendored files.
    """
    cat = _catalogue(shared)
    if isinstance(cat, ToolResult):
        return cat
    found = astgrep_smells(
        shared.matches or [],
        cat,
        shared.functions or [],
        test_files=shared.test_files,
    )
    shared.smells[ASTGREP_SOURCE] = found
    return SourceResult(counts={}, extra={})


def smells_functions_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """too-many-parameters, deep-nesting and file-complexity from lizard's metrics.

    Lizard measures source files only, so test files have none of these.
    """
    cat = _catalogue(shared)
    if isinstance(cat, ToolResult):
        return cat
    found = function_smells(shared.functions or [], cat)
    shared.smells[FUNCTIONS_SOURCE] = {
        section: {
            ident: count
            for ident, count in ids.items()
            if not _exempt(ident.partition(ID_SEP)[0], cfg)
        }
        for section, ids in found.items()
    }
    return SourceResult(counts={}, extra={})


def smells_ts_source(
    root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """TypeScript and JavaScript smells from ESLint, over source and test files."""
    cat = _catalogue(shared)
    if isinstance(cat, ToolResult):
        return cat
    files = _not_exempt([*shared.files, *shared.test_files], cfg)
    found = ts_smells(
        root, files, cat, shared.functions or [], test_files=shared.test_files
    )
    if isinstance(found, ToolResult):
        return found
    shared.smells[TS_SOURCE] = found
    return SourceResult(counts={}, extra={})


def _accepted_records(root: Path) -> list[TraceRecord]:
    records: list[TraceRecord] = []
    for file in sorted((root / ADR_DIR).glob("[0-9]*.md")):
        try:
            front = parse_front_matter(file.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        if front is None or front.fields.get("status") != "accepted":
            continue
        try:
            date = datetime.date.fromisoformat(front.fields.get("date", ""))
        except ValueError:
            date = None
        lists = front.lists
        trace = (lists.get("applies_to", ()), lists.get("enforced_by", ()))
        records.append(TraceRecord(f"{ADR_DIR}/{file.name}", date, *trace))
    return records


def _changed_files(root: Path, cfg: Config) -> list[str]:
    found = git_merge_base(root, cfg)
    outs = [run_git(root, "ls-files", "-z", "--others", "--exclude-standard")]
    outs += (
        [] if found is None else [run_git(root, "diff", "--name-only", "-z", found[1])]
    )
    return [p for out in outs if out for p in out.decode().split("\0") if p]


def adr_trace_source(root: Path, cfg: Config, shared: SharedInputs) -> SourceResult:
    """Section ``adr-trace``, the unstored ``adr-unenforced-edit`` and the governing note."""
    records = _accepted_records(root)
    sections = {s for source in REGISTRY for s in source.sections}
    sections |= {SECTION_PREFIX + smell for smell in shared.catalogue or {}}
    rules = rule_ids(root, cfg.adr_trace.rule_dirs)
    index = IdIndex(frozenset(sections), rules, frozenset(listed_files(root)))
    counts = trace_counts(root, records, index, cfg.adr_trace.since)
    changed = _changed_files(root, cfg) if any(r.applies_to for r in records) else []
    extra: dict[str, object] = {ADR_EDITS: unenforced_edits(records, changed)}
    if (note := governing_note(records, changed)) is not None:
        extra[ADR_NOTE] = note
    return SourceResult(counts={ADR_TRACE: counts}, extra=extra)


REGISTRY: Final[list[Source]] = [
    Source("lizard", "fast", lizard_source, ("functions",)),
    Source("jscpd", "fast", jscpd_source, ("clones",)),
    Source("graph", "fast", graph_source, ("edges",)),
    Source("repo-checks", "fast", repo_checks_source),
    Source("exceptions", "fast", exceptions_source, (EXCEPTION_SECTION,)),
    Source("astgrep", "fast", astgrep_source),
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
    Source(PYTHON_SOURCE, "fast", smells_python_source, (), ("lizard",)),
    Source(ASTGREP_SOURCE, "fast", smells_astgrep_source, (), ("astgrep", "lizard")),
    Source(FUNCTIONS_SOURCE, "fast", smells_functions_source, (), ("lizard",)),
    Source(TS_SOURCE, "full", smells_ts_source, (), ("lizard",)),
    Source(
        "architecture", "fast", architecture_source, ARCH_SECTIONS, ("astgrep", "graph")
    ),
    Source(
        "structure", "fast", structure_source, STRUCTURE_SECTIONS, ("astgrep", "lizard")
    ),
    Source("literals", "fast", literals_source, LITERAL_SECTIONS, ("astgrep",)),
    Source(
        "private-access", "fast", private_access_source, (PRIVATE_ACCESS,), ("astgrep",)
    ),
    Source(
        "schema-coexistence",
        "fast",
        schema_coexistence_source,
        (SCHEMA_COEXISTENCE,),
        ("astgrep",),
    ),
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
    Source("deprecations", "fast", deprecations_source, DEPRECATIONS, ("astgrep",)),
    Source("toctou", "fast", toctou_source, (TOCTOU,), ("astgrep",)),
    Source("writes", "fast", writes_source, WRITE_SECTIONS, ("astgrep",)),
    *reuse_sources(Source, SourceResult),
    Source("charters", "fast", charters_source),
    Source(
        "boundaries", "fast", boundaries_source, (EDGE_SECTION,), ("graph", "astgrep")
    ),
    Source("boundaries-rust", "full", rust_source, (EDGE_SECTION_FULL,)),
    Source("boundaries-native", "full", native_source),
    Source("api-break", "full", api_break_source, (API_BREAK,)),
    Source("dead-code", "full", dead_code_source, DEAD_SECTIONS),
    Source("contract-drift", "full", contract_drift_source, (CONTRACT_DRIFT,)),
    Source("adr-trace", "fast", adr_trace_source, (ADR_TRACE,)),
]


def section_severity(section: str, cfg: Config) -> Severity:
    """Return the configured severity, else the section's default.

    A smell section, ``smell-<id>`` or ``smell-<id>-full``, also takes
    ``[smells.<id>] severity`` and ``[sections.smell-<id>] severity``; every
    smell starts at warn. ``load_catalogue`` has already refused the two
    disagreeing. ``off`` never reaches here: an off smell has no section.
    """
    configured = cfg.section_severity.get(section)
    if configured is not None:
        return configured
    smell_id = smell_of(section)
    if smell_id is not None:
        override = cfg.smells.get(smell_id)
        if override is not None and override.severity in ("fail", "warn"):
            return override.severity
        return cfg.section_severity.get(SECTION_PREFIX + smell_id, "warn")
    return "fail" if section in FAIL_SECTIONS else "warn"


def selected_sources(registry: Sequence[Source], full: bool) -> list[Source]:
    """Return the sources a run uses: every fast one, plus full ones if asked."""
    return [s for s in registry if full or s.cost == "fast"]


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
