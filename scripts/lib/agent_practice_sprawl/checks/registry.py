"""Every source a check can run."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.checks.code_sources import CODE_SOURCES
from agent_practice_sprawl.checks.contract_sources import (
    CONTRACT_SOURCES,
    accepted_records,
    changed_files,
)
from agent_practice_sprawl.checks.design_sources import DESIGN_SOURCES
from agent_practice_sprawl.checks.exceptions import EXCEPTION_SECTION
from agent_practice_sprawl.checks.model import SharedInputs, Source
from agent_practice_sprawl.checks.smell_sources import SMELL_SOURCES
from agent_practice_sprawl.deadcode.scan import DEAD_CODE
from agent_practice_sprawl.decisions.trace import (
    ADR_EDITS,
    ADR_NOTE_KEY as ADR_NOTE,
    ADR_TRACE,
    governing_note,
    trace_counts,
    unenforced_edits,
)
from agent_practice_sprawl.decisions.trace_ids import IdIndex, rule_ids
from agent_practice_sprawl.edgecheck import (
    EDGE_SECTION,
    EDGE_SECTION_FULL,
    boundaries_source,
    charters_source,
    rust_source,
)
from agent_practice_sprawl.files import listed_files
from agent_practice_sprawl.inspect.apibreaks import API_BREAK
from agent_practice_sprawl.inspect.architecture import (
    DEAD_SHIM,
)
from agent_practice_sprawl.records import SourceResult
from agent_practice_sprawl.reuse import reuse_sources
from agent_practice_sprawl.rulegen.cli import native_source
from agent_practice_sprawl.scope import (
    CAPABILITY_SECTION,
)
from agent_practice_sprawl.smells import (
    SECTION_PREFIX,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config
FAIL_SECTIONS: Final = frozenset(
    {"functions", "clones", "edges", DEAD_SHIM, API_BREAK, DEAD_CODE, EXCEPTION_SECTION, CAPABILITY_SECTION}
)  # fmt: skip


def adr_trace_source(root: Path, cfg: Config, shared: SharedInputs) -> SourceResult:
    """Section ``adr-trace``, the unstored ``adr-unenforced-edit`` and the governing note."""
    records = accepted_records(root)
    sections = {s for source in REGISTRY for s in source.sections}
    sections |= {SECTION_PREFIX + smell for smell in shared.catalogue or {}}
    rules = rule_ids(root, cfg.adr_trace.rule_dirs)
    index = IdIndex(frozenset(sections), rules, frozenset(listed_files(root)))
    counts = trace_counts(root, records, index, cfg.adr_trace.since)
    changed = changed_files(root, cfg) if any(r.applies_to for r in records) else []
    extra: dict[str, object] = {ADR_EDITS: unenforced_edits(records, changed)}
    if (note := governing_note(records, changed)) is not None:
        extra[ADR_NOTE] = note
    return SourceResult(counts={ADR_TRACE: counts}, extra=extra)


REGISTRY: Final[list[Source]] = [
    *CODE_SOURCES,
    *DESIGN_SOURCES,
    *SMELL_SOURCES,
    *CONTRACT_SOURCES,
    *reuse_sources(Source, SourceResult),
    Source("charters", "fast", charters_source),
    Source(
        "boundaries", "fast", boundaries_source, (EDGE_SECTION,), ("graph", "astgrep")
    ),
    Source("boundaries-rust", "full", rust_source, (EDGE_SECTION_FULL,)),
    Source("boundaries-native", "full", native_source),
    Source("adr-trace", "fast", adr_trace_source, (ADR_TRACE,)),
]


def selected_sources(registry: Sequence[Source], full: bool) -> list[Source]:
    """Return the sources a run uses: every fast one, plus full ones if asked."""
    return [s for s in registry if full or s.cost == "fast"]
