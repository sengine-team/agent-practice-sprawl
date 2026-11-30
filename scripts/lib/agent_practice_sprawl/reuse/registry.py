"""The reuse package's part in ``check``: its sources and its finding text.

``reuse`` measures sections ``reimplementation`` and ``fork-or-upstream`` from
the shared ast-grep scan and lizard functions. ``reuse-low-use`` measures
``vendor-or-clean-room``; it runs a lockfile tool per dependency, so it is in
the full tier. ``licenses-<ecosystem>``
reads one ecosystem's dependency licenses; it is off without ``[licenses]``.
There is one license source per ecosystem, so a failing tool is that
ecosystem's ``tool-unavailable`` and the others still report.

``sources`` passes in its ``Source`` class and ``records.SourceResult``, because
this module importing ``sources`` would be an import cycle: ``sources`` imports it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.reuse.internals import (
    FORK_OR_UPSTREAM,
    VENDOR_OR_CLEAN_ROOM,
    fork_counts,
    internals_detail,
    vendor_counts,
)
from agent_practice_sprawl.reuse.licenses import license_extra
from agent_practice_sprawl.reuse.manifests import ECOSYSTEMS
from agent_practice_sprawl.reuse.reimplementation import (
    REIMPLEMENTATION,
    reimplementation_detail,
    reimplementations,
)
from agent_practice_sprawl.tools import ToolResult

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.records import SourceResult
    from agent_practice_sprawl.sources import SharedInputs, Source

type Run = Callable[[Path, Config, SharedInputs], SourceResult | ToolResult]


def reuse_sources(source: type[Source], result: type[SourceResult]) -> list[Source]:
    """``reuse``, ``reuse-low-use`` and one ``licenses-<ecosystem>`` source per ecosystem."""

    def reuse(root: Path, cfg: Config, shared: SharedInputs) -> SourceResult:
        matches = shared.matches or []
        found = reimplementations(matches, cfg, shared.functions or [])
        forks = fork_counts(root, cfg, shared.files, matches)
        return result(
            counts={REIMPLEMENTATION: found, FORK_OR_UPSTREAM: forks}, extra={}
        )

    def low_use(root: Path, cfg: Config, shared: SharedInputs) -> SourceResult:
        found = vendor_counts(root, cfg, shared.files, shared.matches or [])
        return result(counts={VENDOR_OR_CLEAN_ROOM: found}, extra={})

    def licenses(ecosystem: str) -> Run:
        def run(
            root: Path, cfg: Config, _shared: SharedInputs
        ) -> SourceResult | ToolResult:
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
