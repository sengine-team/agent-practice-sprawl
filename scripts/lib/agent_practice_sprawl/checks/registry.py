"""Every source a check can run."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.adrtrace import (
    EDITS_KEY as ADR_EDITS,
    NOTE_KEY as ADR_NOTE,
    SECTION as ADR_TRACE,
    governing_note,
    trace_counts,
    unenforced_edits,
)
from agent_practice_sprawl.adrtrace_ids import IdIndex, rule_ids
from agent_practice_sprawl.arch_history import HISTORY_SECTIONS
from agent_practice_sprawl.architecture import (
    DEAD_SHIM,
    LITERAL_SECTIONS,
    SECTIONS as ARCH_SECTIONS,
    STRUCTURE_SECTIONS,
)
from agent_practice_sprawl.checks.code_sources import (
    astgrep_source,
    exceptions_source,
    graph_source,
    jscpd_source,
    lizard_source,
    repo_checks_source,
)
from agent_practice_sprawl.checks.contract_sources import (
    accepted_records,
    api_break_source,
    changed_files,
    contract_drift_source,
    dead_code_source,
    deprecations_source,
    private_access_source,
    schema_coexistence_source,
    toctou_source,
    writes_source,
)
from agent_practice_sprawl.checks.design_sources import (
    arch_history_source,
    architecture_source,
    cochange_source,
    folder_sprawl_source,
    history_source,
    literals_source,
    module_cohesion_source,
    module_cycles_source,
    module_fan_source,
    module_shallow_source,
    module_weight_source,
    scope_source,
    structure_source,
)
from agent_practice_sprawl.checks.exceptions import EXCEPTION_SECTION
from agent_practice_sprawl.checks.model import SharedInputs, Source
from agent_practice_sprawl.checks.smell_sources import (
    smells_astgrep_source,
    smells_functions_source,
    smells_python_source,
    smells_ts_source,
)
from agent_practice_sprawl.contracts.check import SECTION as CONTRACT_DRIFT
from agent_practice_sprawl.contracts.schemas import SECTION as SCHEMA_COEXISTENCE
from agent_practice_sprawl.cycles.check import SECTION as MODULE_CYCLES
from agent_practice_sprawl.edgecheck.check import (
    boundaries_source,
    charters_source,
    rust_source,
)
from agent_practice_sprawl.edgecheck.findings import EDGE_SECTION, EDGE_SECTION_FULL
from agent_practice_sprawl.files import listed_files
from agent_practice_sprawl.modshape.cohesion import SECTION as MODULE_COHESION
from agent_practice_sprawl.modshape.fan import FAN_IN, FAN_OUT
from agent_practice_sprawl.modshape.folder_sprawl import SECTION as FOLDER_SPRAWL
from agent_practice_sprawl.modshape.shallow import SECTION as MODULE_SHALLOW
from agent_practice_sprawl.modshape.weight import SECTION as MODULE_WEIGHT
from agent_practice_sprawl.privacy.access import SECTION as PRIVATE_ACCESS
from agent_practice_sprawl.privacy.deprecations import SECTIONS as DEPRECATIONS
from agent_practice_sprawl.records import SourceResult
from agent_practice_sprawl.reuse.registry import reuse_sources
from agent_practice_sprawl.rulegen.cli import native_source
from agent_practice_sprawl.scope_measure import (
    CAPABILITY_SECTION,
    COCHANGE_SECTION,
    SCOPE_SECTIONS,
)
from agent_practice_sprawl.smells import SECTION_PREFIX
from agent_practice_sprawl.smells_combine import (
    ASTGREP_SOURCE,
    FUNCTIONS_SOURCE,
    PYTHON_SOURCE,
    TS_SOURCE,
)
from agent_practice_sprawl.toolgates import API_BREAK, DEAD_CODE, DEAD_SECTIONS
from agent_practice_sprawl.writes.check import SECTIONS as WRITE_SECTIONS
from agent_practice_sprawl.writes.toctou import SECTION as TOCTOU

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


def selected_sources(registry: Sequence[Source], full: bool) -> list[Source]:
    """Return the sources a run uses: every fast one, plus full ones if asked."""
    return [s for s in registry if full or s.cost == "fast"]
