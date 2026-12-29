"""The reuse package's part in ``check``: its sources and its finding text.

``reuse`` measures sections ``reimplementation`` and ``fork-or-upstream`` from
the shared ast-grep scan and lizard functions. ``reuse-low-use`` measures
``vendor-or-clean-room``; it runs a lockfile tool per dependency, so it is in
the full tier. ``licenses-<ecosystem>``
reads one ecosystem's dependency licenses; it is off without ``[licenses]``.
There is one license source per ecosystem, so a failing tool is that
ecosystem's ``tool-unavailable`` and the others still report.

``sources`` imports this module and passes in its ``Source`` class. What this module
needs from ``sources`` is declared here as ``Inputs`` and ``SourceFactory``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, Protocol

from agent_practice_sprawl.readers.python_target import PythonTargets
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.reuse.internals import (
    FORK_OR_UPSTREAM,
    VENDOR_OR_CLEAN_ROOM,
    fork_counts,
    internals_detail,
    vendor_counts,
)
from agent_practice_sprawl.reuse.licenses import license_extra
from agent_practice_sprawl.reuse.reimplementation import (
    REIMPLEMENTATION,
    reimplementation_detail,
    reimplementations,
)
from agent_practice_sprawl.reuse_config import ECOSYSTEMS

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.records import SourceResult
    from agent_practice_sprawl.reuse.reimplementation import Functions, Matches


class Inputs(Protocol):
    """What these sources read from ``sources.SharedInputs``."""

    @property
    def files(self) -> Sequence[str]: ...
    @property
    def functions(self) -> Functions | None: ...
    @property
    def matches(self) -> Matches | None: ...


type Run = Callable[[Path, Config, Inputs], SourceResult | ToolResult]


class SourceFactory[S](Protocol):
    """How ``sources.Source`` is built from a name, a cost and a run function."""

    def __call__(
        self,
        name: str,
        cost: Literal["fast", "full"],
        run: Run,
        sections: tuple[str, ...] = ...,
        requires: tuple[str, ...] = ...,
    ) -> S: ...


def reuse_sources[S](source: SourceFactory[S], result: type[SourceResult]) -> list[S]:
    """``reuse``, ``reuse-low-use`` and one ``licenses-<ecosystem>`` source per ecosystem."""

    def reuse(root: Path, cfg: Config, shared: Inputs) -> SourceResult:
        matches = shared.matches or []
        found = reimplementations(
            matches, cfg, shared.functions or [], PythonTargets(root)
        )
        forks = fork_counts(root, cfg, shared.files, matches)
        return result(
            counts={REIMPLEMENTATION: found, FORK_OR_UPSTREAM: forks}, extra={}
        )

    def low_use(root: Path, cfg: Config, shared: Inputs) -> SourceResult:
        found = vendor_counts(root, cfg, shared.files, shared.matches or [])
        return result(counts={VENDOR_OR_CLEAN_ROOM: found}, extra={})

    def licenses(ecosystem: str) -> Run:
        def run(root: Path, cfg: Config, _shared: Inputs) -> SourceResult | ToolResult:
            found = license_extra(root, cfg.reuse.licenses, ecosystem)
            if isinstance(found, ToolResult):
                return found
            return result(counts={}, extra=found)

        return run

    fast = (REIMPLEMENTATION, FORK_OR_UPSTREAM)
    return [
        source("reuse", "fast", reuse, fast, ("astgrep", "lizard")),
        source("reuse-low-use", "full", low_use, (VENDOR_OR_CLEAN_ROOM,), ("astgrep",)),
        *(source(f"licenses-{e}", "full", licenses(e)) for e in ECOSYSTEMS),
    ]


def reuse_detail(
    section: str, ident: str, value: int, extra: Mapping[str, object], cfg: Config
) -> str | None:
    """The finding text for a reuse section, else ``None``.

    ``extra`` is the measurement's extras, which hold the license reports.
    """
    if section == REIMPLEMENTATION:
        return reimplementation_detail(ident, cfg)
    return internals_detail(section, ident, value, extra)
