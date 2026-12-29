"""What a source is, and the inputs sources share.

A source may store what it computed in ``SharedInputs`` so other sources reuse
it. Each source writes only its own field: ``lizard`` writes ``functions`` and
``graph`` writes ``edges``. No two threads write the same field, so no lock is
needed.

A source that reads a shared field names its producer in ``requires``. It
then starts its own work only after the producer has finished well. If the
producer failed, timed out or was not selected, the reader is unavailable
with the reason ``needs <producer>``. A field read without ``requires`` may
still be empty.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.files import matches as glob_matches
from agent_practice_sprawl.readers.astgrep import ASTGREP_TIMEOUT
from agent_practice_sprawl.readers.graph import FileEdge

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from agent_practice_sprawl.baseline import Baseline, Counts
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.functions import FunctionMetric
    from agent_practice_sprawl.readers.matches import Match
    from agent_practice_sprawl.readers.tool_result import ToolResult
    from agent_practice_sprawl.records import SourceResult
    from agent_practice_sprawl.smells import Smell

Cost = Literal["fast", "full"]
type Outcome = SourceResult | ToolResult
"""What a source gives: its counts, or the failure of the tool it ran."""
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
    functions: list[FunctionMetric] = field(default_factory=list["FunctionMetric"])
    edges: list[FileEdge] = field(default_factory=list[FileEdge])
    shell_graph: set[str] | None = None
    shell_gaps: set[str] = field(default_factory=set[str])
    structural_edges: list[FileEdge] = field(default_factory=list[FileEdge])
    matches: list[Match] = field(default_factory=list["Match"])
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

    @property
    def all_edges(self) -> list[FileEdge]:
        """The import graph's edges, then those of shell scripts and C++ includes."""
        return [*self.edges, *self.structural_edges]


@dataclass(frozen=True)
class Source:
    """A named measurement.

    ``sections`` lists the sections the source owns. When the source fails,
    those sections are not judged and their baseline entries are kept.
    ``requires`` names the sources whose ``SharedInputs`` field it reads.
    """

    name: str
    cost: Cost
    run: Callable[[Path, Config, SharedInputs], Outcome]
    sections: tuple[str, ...] = ()
    requires: tuple[str, ...] = ()


def is_exempt(path: str, cfg: Config) -> bool:
    """Generated and vendored files: no smell counts in them."""
    return glob_matches(path, cfg.generated) or glob_matches(path, cfg.vendor)


def not_exempt(paths: Sequence[str], cfg: Config) -> list[str]:
    return [path for path in paths if not is_exempt(path, cfg)]
