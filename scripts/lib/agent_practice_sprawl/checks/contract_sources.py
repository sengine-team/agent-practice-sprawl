"""Sources that guard an agreement: public APIs, private names, file writes, schemas and decisions."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

from agent_practice_sprawl.adrfront import parse_front_matter
from agent_practice_sprawl.adrlint import ADR_DIR
from agent_practice_sprawl.adrtrace import TraceRecord
from agent_practice_sprawl.apibreaks import api_breaks
from agent_practice_sprawl.checks.model import SharedInputs, not_exempt
from agent_practice_sprawl.contracts.check import (
    NOTE_KEY as CONTRACT_NOTE_KEY,
    SECTION as CONTRACT_DRIFT,
    contract_drift,
)
from agent_practice_sprawl.contracts.schemas import (
    SECTION as SCHEMA_COEXISTENCE,
    coexistence,
    shapes,
)
from agent_practice_sprawl.deadcode import dead_code
from agent_practice_sprawl.gitcalls import merge_base as git_merge_base, run_git
from agent_practice_sprawl.privacy.access import (
    SECTION as PRIVATE_ACCESS,
    private_access,
)
from agent_practice_sprawl.privacy.deprecations import deprecation_counts
from agent_practice_sprawl.records import SourceResult
from agent_practice_sprawl.toolgates import (
    API_NOTE_KEY,
    GateOutput,
    gate_parts,
    merge_base,
)
from agent_practice_sprawl.tools import ToolResult
from agent_practice_sprawl.writes.check import NOTES_KEY as WRITE_NOTES, write_findings
from agent_practice_sprawl.writes.sites import write_sites
from agent_practice_sprawl.writes.toctou import SECTION as TOCTOU, toctou_counts

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Config


def private_access_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``private-access``, from the ast-grep scan; see ``privacy.access``."""
    counts = private_access(
        shared.matches or [], cfg, not_exempt(shared.files, cfg), shared.test_files
    )  # fmt: skip
    return SourceResult(counts={PRIVATE_ACCESS: counts}, extra={})


def schema_coexistence_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Section ``schema-coexistence``, from the ast-grep scan; see ``contracts.schemas``."""
    found = shapes(shared.matches or [], set(shared.test_files))
    counts = coexistence(found, cfg.contracts.schema_sources)
    return SourceResult(counts={SCHEMA_COEXISTENCE: counts}, extra={})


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
    files = not_exempt(shared.files, cfg)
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
    sources = not_exempt(shared.files, cfg)
    return _gate_result(
        dead_code(root, sources, shared.test_files, vendor=cfg.vendor), shared
    )


def accepted_records(root: Path) -> list[TraceRecord]:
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


def changed_files(root: Path, cfg: Config) -> list[str]:
    found = git_merge_base(root, cfg)
    outs = [run_git(root, "ls-files", "-z", "--others", "--exclude-standard")]
    outs += (
        [] if found is None else [run_git(root, "diff", "--name-only", "-z", found[1])]
    )
    return [p for out in outs if out for p in out.decode().split("\0") if p]
