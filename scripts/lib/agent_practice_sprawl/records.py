"""The records a measurement passes between modules: what each source measured,
what every source together gathered, and the measurement ``check`` judges.

They name no smell or reader type, so ``agent_practice_sprawl.base`` holds them and every
module that reads a measurement can import them without importing ``agent_practice_sprawl.check``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, NamedTuple, TypedDict

if TYPE_CHECKING:
    from agent_practice_sprawl.baseline import Counts


class WideFolder(TypedDict):
    folder: str
    kind: Literal["source", "test"]
    files: int
    limit: int


@dataclass(frozen=True)
class Measurement:
    module_lines: dict[str, int]
    counts: dict[str, dict[str, int]]
    extra: dict[str, object]
    large_files: dict[str, int]
    unavailable: dict[str, str]
    sections_by_source: dict[str, list[str]]
    runtimes: dict[str, float] = field(default_factory=dict)
    full_only: list[str] = field(default_factory=list)
    """Selected sources that run only with ``full``; init does not block on them."""
    smell_fixes: dict[str, str] = field(default_factory=dict)
    """Smell id to the catalogue's fix sentence, for the report."""
    module_source_lines: dict[str, int] = field(default_factory=dict)
    """Each module's source lines alone; ``module_lines`` less this is its test lines."""
    large_test_files: dict[str, int] = field(default_factory=dict)
    """Test files above ``[growth] test_warn_lines``, minus generated and vendor ones."""
    function_metrics: dict[str, tuple[int, int]] = field(default_factory=dict)
    module_source_exts: dict[str, list[str]] = field(default_factory=dict)
    wide_folders: list[WideFolder] = field(default_factory=list)


@dataclass(frozen=True)
class SourceResult:
    """What a source measured. ``skipped`` names owned sections it could not
    measure this run without failing; they are not judged and keep their
    baseline entries."""

    counts: Counts = field(default_factory=dict[str, dict[str, int]])
    extra: dict[str, object] = field(default_factory=dict[str, object])
    skipped: tuple[str, ...] = ()


class GateOutput(NamedTuple):
    """What a gate measured: ``counts`` is section -> identity -> count.

    ``notes`` are shown but do not skip anything. ``carry`` lists identity
    prefixes whose stored entries are kept because their tool is absent.
    ``skip`` leaves every section in ``counts`` unjudged; ``notes`` then say why,
    and the check fails with them.
    """

    counts: dict[str, dict[str, int]]
    notes: tuple[str, ...] = ()
    carry: tuple[str, ...] = ()
    skip: bool = False


class SourceRun(NamedTuple):
    """Everything ``run_sources`` gathered. ``skipped`` maps a source to the
    owned sections it skipped."""

    counts: Counts
    extra: dict[str, object]
    unavailable: dict[str, str]
    runtimes: dict[str, float]
    skipped: dict[str, list[str]]
