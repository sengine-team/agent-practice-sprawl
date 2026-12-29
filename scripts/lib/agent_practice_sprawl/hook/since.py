"""The Stop hook's glue to the since-last-pass size check."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from agent_practice_sprawl.diffsize.since_pass import (
    IDENTITY,
    Measured,
    discard,
    measure,
    promote,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.findings import Finding


class SinceState(Protocol):
    """The hook state this file reads and moves: the base and the pending base."""

    last_pass_tree: str | None
    pending_pass_tree: str | None


@dataclass(frozen=True)
class Stop:
    """Where one stop works: the repo, the state folder and the time it must end by."""

    root: Path
    folder: Path
    deadline: float


def measure_since(stop: Stop, cfg: Config | None, state: SinceState) -> Measured:
    """Size the work since the base; a chunk that blocked last stop is the base now."""
    if cfg is None:
        return Measured()
    state.last_pass_tree = state.pending_pass_tree or state.last_pass_tree
    state.pending_pass_tree = None
    return measure(stop.root, cfg, state.last_pass_tree, stop.folder, stop.deadline)


def keep_snapshot(
    stop: Stop,
    state: SinceState,
    measured: Measured,
    outcome: tuple[str, Sequence[Finding]],
) -> str | None:
    """Keep this stop's snapshot as the new base after a pass, a size block or a reset.

    A stop with no fail records a pass. A stop that blocked on the size since
    the last pass records a pending base, which the next stop adopts. A stop
    whose base lost its objects starts again from its own snapshot. Anything
    else drops the snapshot. Returns the notes from measuring and keeping, joined, or None.
    """
    result, findings = outcome
    tree = measured.snapshot
    size_block = result == "blocked" and any(
        f.identity == IDENTITY and f.severity == "fail" for f in findings
    )
    advance = measured.reset or not any(f.severity == "fail" for f in findings)
    kept = None
    if tree is None or not (advance or size_block):
        discard(stop.folder)
    elif (kept := promote(stop.root, stop.folder, tree, stop.deadline)) is None:
        if advance:
            state.last_pass_tree = tree
        else:
            state.pending_pass_tree = tree
    return "; ".join(n for n in (measured.note, kept) if n) or None
