"""One proposal of the weekly report."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

type Kind = Literal[
    "extract-library",
    "promote-package",
    "split-repo",
    "sync-drift",
    "remove-stale-copy",
    "declare-link",
    "history-growth",
    "copied-library-file",
    "vulnerability",
]


@dataclass(frozen=True)
class Proposal:
    kind: Kind
    ident: str
    """The ``id`` of the snapshot item the proposal is about."""
    title: str
    evidence: tuple[str, ...]
    next_step: str
    held: int
    """ISO weeks in a row, ending with the current run's week, whose scan found
    this item. The current week is week 1; weeks whose scan did not run are
    not counted (see ``skipped``). 1 for the at-once kinds."""
    needed: int
    """Weeks it must hold before it is proposed; 1 for the at-once kinds."""
    skipped: int = 0
    """Weeks passed over because the scan for this kind did not run."""

    @property
    def watching(self) -> bool:
        return self.held < self.needed
