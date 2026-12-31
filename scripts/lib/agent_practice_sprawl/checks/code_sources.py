"""Sources that read the code itself: functions, clones, imports, repo checks and the ast-grep scan."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.checks.exceptions import EXCEPTION_SECTION, exception_counts
from agent_practice_sprawl.checks.model import (
    ALL_IDS_PREFIX,
    DECLARED_IMPORTS,
    UNPACKAGED_PYTHON,
    Outcome,
    SharedInputs,
    Source,
)
from agent_practice_sprawl.checks.repo_checks import (
    HYGIENE_NOTE_KEY,
    hygiene_check,
    rejected_present,
    run_boundaries,
)
from agent_practice_sprawl.files import matches as glob_matches
from agent_practice_sprawl.readers.astgrep import SGCONFIG, TEST_SGCONFIG, run_astgrep
from agent_practice_sprawl.readers.depcruise_graph import ts_file_edges, ts_read_files
from agent_practice_sprawl.readers.duplication import run_jscpd
from agent_practice_sprawl.readers.functions import function_ids, run_lizard
from agent_practice_sprawl.readers.graph import (
    EDGE_IMPORTERS,
    GRAPH_NOTES,
    FileEdge,
    module_edges,
)
from agent_practice_sprawl.readers.grimp_graph import (
    graph_python_files,
    python_file_edges,
)
from agent_practice_sprawl.readers.package_coverage import python_packages
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.records import SourceResult
from agent_practice_sprawl.shscan import (
    UNRESOLVED_KEY,
    scan_shell,
    shell_files,
    source_edges,
    unresolved_sources,
)
from agent_practice_sprawl.smells import suffixless_smells

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.matches import Match
BOUNDARY_TIMEOUT: Final = 15.0


def lizard_source(root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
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


def jscpd_source(root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Section ``clones``: copied lines per pair of files."""
    pairs = run_jscpd(root, shared.files, cfg.dup_min_lines)
    if isinstance(pairs, ToolResult):
        return pairs
    return SourceResult(counts={"clones": pairs})


def graph_source(root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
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
    return SourceResult(extra=extra)


def exceptions_source(_root: Path, cfg: Config, _shared: SharedInputs) -> SourceResult:
    """Section ``exceptions``: each ``[[exception]]`` edge id, valued 1."""
    return SourceResult(*exception_counts(cfg))


def astgrep_source(root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Scan source files with every rule and test files with test rules; fills ``matches``.

    Generated and vendored files are not scanned. Owns no sections.
    """
    source_paths = [
        path
        for path in shared.files
        if not glob_matches(path, cfg.generated) and not glob_matches(path, cfg.vendor)
    ]
    test_paths = [
        path
        for path in shared.test_files
        if not glob_matches(path, cfg.generated) and not glob_matches(path, cfg.vendor)
    ]
    found = run_astgrep(root, source_paths, SGCONFIG, timeout=shared.astgrep_timeout)
    if isinstance(found, ToolResult):
        return found
    test_found: list[Match] = []
    if test_paths:
        scanned = run_astgrep(
            root, test_paths, TEST_SGCONFIG, timeout=shared.astgrep_timeout
        )
        if isinstance(scanned, ToolResult):
            return scanned
        test_found = scanned
    scripts = shell_files(
        root, [p for p in (*source_paths, *test_paths) if not PurePosixPath(p).suffix]
    )
    suffixless = suffixless_smells(root, scripts, timeout=shared.astgrep_timeout)
    if isinstance(suffixless, ToolResult):
        return suffixless
    shared.matches = [*found, *test_found, *suffixless]
    return SourceResult()


CODE_SOURCES: Final = (
    Source("lizard", "fast", lizard_source, ("functions",)),
    Source("jscpd", "fast", jscpd_source, ("clones",)),
    Source("graph", "fast", graph_source, ("edges",)),
    Source("repo-checks", "fast", repo_checks_source),
    Source("exceptions", "fast", exceptions_source, (EXCEPTION_SECTION,)),
    Source("astgrep", "fast", astgrep_source),
)
