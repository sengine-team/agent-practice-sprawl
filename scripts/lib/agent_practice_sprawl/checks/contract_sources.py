"""Sources that guard an agreement: public APIs, private names, file writes, schemas and decisions."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.checks.model import Outcome, SharedInputs, Source, not_exempt
from agent_practice_sprawl.contracts.check import (
    CONTRACT_DRIFT,
    CONTRACT_NO_BASE_KEY,
    CONTRACT_NOTE_KEY,
    NO_BASE,
    contract_drift,
)
from agent_practice_sprawl.contracts.schema_shapes import shapes
from agent_practice_sprawl.contracts.schemas import SCHEMA_COEXISTENCE, coexistence
from agent_practice_sprawl.deadcode.scan import DEAD_SECTIONS, dead_code
from agent_practice_sprawl.decisions.front_matter import parse_front_matter
from agent_practice_sprawl.decisions.lint import ADR_DIR
from agent_practice_sprawl.decisions.trace import TraceRecord
from agent_practice_sprawl.inspect.apibreaks import (
    API_BREAK,
    API_NO_BASE_KEY,
    API_NOTE_KEY,
    api_breaks,
)
from agent_practice_sprawl.privacy import (
    DEPRECATIONS,
    PRIVATE_ACCESS,
    deprecation_counts,
    private_access,
)
from agent_practice_sprawl.readers.gitcalls import merge_base, run_git
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.records import GateOutput, SourceResult
from agent_practice_sprawl.writes.check import (
    WRITE_NOTES,
    WRITE_SECTIONS,
    write_findings,
)
from agent_practice_sprawl.writes.sites import write_sites
from agent_practice_sprawl.writes.toctou import TOCTOU, toctou_counts

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config import Config


def private_access_source(_root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Section ``private-access``, from the ast-grep scan; see ``privacy.access``."""
    counts = private_access(
        shared.matches, cfg, not_exempt(shared.files, cfg), shared.test_files
    )  # fmt: skip
    return SourceResult(counts={PRIVATE_ACCESS: counts})


def schema_coexistence_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> Outcome:
    """Section ``schema-coexistence``, from the ast-grep scan; see ``contracts.schemas``."""
    found = shapes(shared.matches, set(shared.test_files))
    counts = coexistence(found, cfg.contracts.schema_sources)
    return SourceResult(counts={SCHEMA_COEXISTENCE: counts})


def toctou_source(_root: Path, _cfg: Config, shared: SharedInputs) -> Outcome:
    """Section ``toctou``, from the ast-grep scan of source files; see ``writes.toctou``."""
    counts = toctou_counts(shared.matches, set(shared.test_files))
    return SourceResult(counts={TOCTOU: counts})


def writes_source(_root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """``write-capability`` and ``write-ownership``; see ``writes.check``."""
    repo = [*shared.files, *shared.test_files]
    sites = write_sites(shared.matches, cfg.writes.sql_calls, repo, cfg.python_roots)
    found = write_findings(cfg, sites, repo, set(shared.test_files))
    extra: dict[str, object] = {WRITE_NOTES: list(found.notes)} if found.notes else {}
    return SourceResult(counts=found.counts, extra=extra)


def deprecations_source(_root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """``deprecated-callers`` and ``shim-without-deprecation``; see ``privacy.deprecations``."""
    files = not_exempt(shared.files, cfg)
    counts = deprecation_counts(shared.matches, cfg, files, shared.test_files)
    return SourceResult(counts=counts)


def _gate_parts(
    found: GateOutput, baseline: Baseline | None, note_key: str = API_NOTE_KEY
) -> tuple[dict[str, dict[str, int]], dict[str, object], tuple[str, ...]]:
    """``(counts, extra, skipped)`` for a gate's source result.

    Counts include each section's stored entries under ``found.carry``, whose
    tool is absent, so they stay as they are. A skip judges no section.
    """
    notes = "; ".join(found.notes)
    if found.skip:
        return {}, {API_NO_BASE_KEY: notes}, tuple(found.counts)
    extra: dict[str, object] = {note_key: notes} if notes else {}
    stored = baseline.sections if baseline else {}
    counts = {
        section: ids
        | {
            ident: entry.value
            for ident, entry in stored.get(section, {}).items()
            if ident.startswith(found.carry)
        }
        for section, ids in found.counts.items()
    }
    return counts, extra, ()


def _gate_result(found: GateOutput | ToolResult, shared: SharedInputs) -> Outcome:
    if isinstance(found, ToolResult):
        return found
    counts, extra, skipped = _gate_parts(found, shared.baseline)
    return SourceResult(counts=counts, extra=extra, skipped=skipped)


def api_break_source(root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Section ``arch-api-break``: public API breaks against the merge-base."""
    return _gate_result(api_breaks(root, cfg), shared)


def contract_drift_source(root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Section ``contract-drift``; see ``contracts.check``."""
    contracts = cfg.contracts
    wants_base = contracts.ts_packages or any(gen.inputs for gen in contracts.generated)
    base = merge_base(root, None) if wants_base else None
    found = contract_drift(root, contracts, base[1] if base else None)
    if isinstance(found, ToolResult):
        return found
    gate = GateOutput({CONTRACT_DRIFT: found.counts}, found.notes, found.carry)
    counts, extra, _ = _gate_parts(gate, shared.baseline, CONTRACT_NOTE_KEY)
    for ident in found.restored:
        counts[CONTRACT_DRIFT].pop(ident, None)
    if contracts.ts_packages and base is None:
        extra[CONTRACT_NO_BASE_KEY] = NO_BASE
    return SourceResult(counts=counts, extra=extra)


def dead_code_source(root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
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
    found = merge_base(root, cfg)
    outs = [run_git(root, "ls-files", "-z", "--others", "--exclude-standard")]
    outs += (
        [] if found is None else [run_git(root, "diff", "--name-only", "-z", found[1])]
    )
    return [p for out in outs if out for p in out.decode().split("\0") if p]


CONTRACT_SOURCES: Final = (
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
    Source("deprecations", "fast", deprecations_source, DEPRECATIONS, ("astgrep",)),
    Source("toctou", "fast", toctou_source, (TOCTOU,), ("astgrep",)),
    Source("writes", "fast", writes_source, WRITE_SECTIONS, ("astgrep",)),
    Source("api-break", "full", api_break_source, (API_BREAK,)),
    Source("dead-code", "full", dead_code_source, DEAD_SECTIONS),
    Source("contract-drift", "full", contract_drift_source, (CONTRACT_DRIFT,)),
)
