"""The three measurement sources of the boundary check, and their findings for ``check``.

``charters`` judges the charters themselves and needs no tool. ``boundaries``
(fast) judges Python, TypeScript, C++ and shell edges and owns ``boundary-edges``.
``boundaries-rust`` (full) judges Rust edges and owns ``boundary-edges-full``.
Each stores its findings in ``Measurement.extra`` as rows, which
``edge_findings`` turns back into findings.
"""

from __future__ import annotations

import datetime
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, Protocol

from agent_practice_sprawl.boundaries.charters import charter_findings
from agent_practice_sprawl.boundaries.overlaps import has_boundary_charter
from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.edgecheck.edges import (
    cpp_edges,
    external_edges,
    file_edges,
    local_names,
    shell_edges,
)
from agent_practice_sprawl.edgecheck.findings import (
    EDGE_SECTION,
    EDGE_SECTION_FULL,
    boundary_findings,
    edge_counts,
)
from agent_practice_sprawl.edgecheck.languages import module_langs
from agent_practice_sprawl.edgecheck.rules import owner_of
from agent_practice_sprawl.edgecheck.rust import rust_edges
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.jsonshape import is_list
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.records import SourceResult
from agent_practice_sprawl.shscan import scan_shell, shell_files

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from agent_practice_sprawl.config import Config, Severity
    from agent_practice_sprawl.edgecheck.edges import Lang
    from agent_practice_sprawl.readers.graph import FileEdge
    from agent_practice_sprawl.readers.matches import Match
    from agent_practice_sprawl.records import Measurement

CHARTER_KEY: Final = "charter-findings"
EDGE_KEY: Final = "boundary-findings"
EDGE_KEY_FULL: Final = "boundary-findings-full"
MANIFEST: Final = "Cargo.toml"


class Inputs(Protocol):
    """What the sources read from ``sources.SharedInputs``."""

    @property
    def files(self) -> list[str]: ...
    @property
    def test_files(self) -> list[str]: ...
    @property
    def edges(self) -> list[FileEdge] | None: ...
    @property
    def matches(self) -> list[Match] | None: ...


def _rows(key: str, findings: Iterable[Finding]) -> dict[str, object]:
    rows = [[f.kind, f.identity, f.detail, f.severity] for f in findings]
    return {key: rows} if rows else {}


def charters_source(_root: Path, cfg: Config, shared: Inputs) -> SourceResult:
    """``charter-mismatch`` and ``charter-empty``, over source and test files."""
    found = charter_findings(cfg, [*shared.files, *shared.test_files])
    return SourceResult(counts={}, extra=_rows(CHARTER_KEY, found))


def boundaries_source(root: Path, cfg: Config, shared: Inputs) -> SourceResult:
    """Python, TypeScript, C++ and shell edges against the charters.

    With no boundary charter anywhere the section is skipped, so no empty
    ``boundary-edges`` key is stored and the first charter seeds it. Otherwise
    every shell script in a module is scanned, since a charted module's
    scripts may be sourced by any other. A missing ``shfmt`` is a
    ``tool-unavailable`` warning for shell, never a pass; the other languages
    are still judged, and shell exceptions are not called unmatched.
    """
    if not any(has_boundary_charter(m) for m in cfg.modules):
        return SourceResult(counts={}, extra={}, skipped=(EDGE_SECTION,))
    files = set(shared.files)
    owner = owner_of(cfg)
    scripts = [
        p
        for p in shell_files(root)
        if p in files and owner(p) not in CHARTERLESS_MODULES
    ]
    found = [m for m in shared.matches or [] if m.path in files]
    edges = [
        *file_edges(shared.edges or []),
        *external_edges(found, local_names(files)),
        *cpp_edges(root, cfg, found),
    ]
    scanned: set[Lang] = {"python", "ts", "cpp"}
    scan = scan_shell(root, scripts)
    complete = False
    if isinstance(scan, ToolResult):
        notes = [Finding("tool-unavailable", "shell", scan.error, "warn")]
    else:
        shell, notes = shell_edges(scan)
        edges += shell
        scanned.add("shell")
        complete = not notes
    present = module_langs(cfg, files, scripts)
    judged = boundary_findings(
        cfg, edges, datetime.date.today(), scanned=scanned, present=present
    )
    return SourceResult(
        counts={EDGE_SECTION: edge_counts(cfg, edges)},
        extra=_rows(EDGE_KEY, [*judged, *notes]),
        skipped=() if complete else (EDGE_SECTION,),
    )


def _manifests(root: Path, files: Iterable[str]) -> list[str]:
    """The nearest ``Cargo.toml`` above each measured ``.rs`` file."""
    found: set[str] = set()
    for path in files:
        if path.endswith(".rs"):
            for folder in PurePosixPath(path).parents:
                manifest = (folder / MANIFEST).as_posix()
                if (root / manifest).is_file():
                    found.add(manifest)
                    break
    return sorted(found)


def rust_source(root: Path, cfg: Config, shared: Inputs) -> SourceResult | ToolResult:
    """Rust crate and module edges against the charters, with cargo and cargo-modules.

    With no boundary charter anywhere the section is skipped, as in
    ``boundaries_source``, so the first charter seeds it.
    """
    if not any(has_boundary_charter(m) for m in cfg.modules):
        return SourceResult(counts={}, extra={}, skipped=(EDGE_SECTION_FULL,))
    edges = rust_edges(root, _manifests(root, shared.files))
    if isinstance(edges, ToolResult):
        return edges
    present = module_langs(cfg, shared.files)
    judged = boundary_findings(
        cfg, edges, datetime.date.today(), scanned={"rust"}, present=present
    )
    return SourceResult(
        counts={EDGE_SECTION_FULL: edge_counts(cfg, edges)},
        extra=_rows(EDGE_KEY_FULL, judged),
    )


def _severity(value: object) -> Severity | None:
    if value == "fail":
        return "fail"
    return "warn" if value == "warn" else None


def edge_findings(m: Measurement) -> list[Finding]:
    """The findings the three sources stored in ``m.extra``."""
    findings: list[Finding] = []
    for key in (CHARTER_KEY, EDGE_KEY, EDGE_KEY_FULL):
        rows = m.extra.get(key)
        for row in rows if is_list(rows) else []:
            if not is_list(row) or len(row) != 4:
                continue
            kind, identity, detail, severity = row
            level = _severity(severity)
            if isinstance(kind, str) and isinstance(identity, str) and level:
                findings.append(Finding(kind, identity, str(detail), level))
    return findings
