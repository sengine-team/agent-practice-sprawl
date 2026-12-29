"""What a baseline holds."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from agent_practice_sprawl.names import STATE

BASELINE_NAME: Final = "baseline.json"
BASELINE_PATH: Final = Path(STATE) / BASELINE_NAME
ID_SEP: Final = "::"
"""Separates the path or module from the name in ``path::name`` identities."""

type Counts = dict[str, dict[str, int]]
"""Section name -> identity -> value, as sources measure them."""


class BaselineError(ValueError):
    """The baseline file cannot be read or has the wrong shape."""


@dataclass
class Entry:
    value: int
    reason: str | None = None
    accepted: str | None = None
    expires: str | None = None


@dataclass(frozen=True)
class Seen:
    """When an identity was first measured, and the lowest value since.

    ``date`` is ISO ``YYYY-MM-DD``.
    """

    date: str
    value: int


BOUNDARY_RULE: Final = 1
"""Raised when a stored boundary section needs a one-time re-seed."""


@dataclass
class Baseline:
    """Section name -> identity -> entry. Edges always have the value 1.

    ``graph_rule`` is the ``graph.GRAPH_RULE`` the graph-derived sections
    were last seeded with; 0 means a baseline written before it was recorded.

    ``boundary_rule`` is the ``BOUNDARY_RULE`` the ``boundary-edges`` and
    ``boundary-edges-full`` sections were last judged under. A file without
    it reads as 0: written before charterless runs stopped storing those
    sections empty. It is written and read only with one of them.

    ``first_seen`` is section -> identity -> ``Seen`` for the things a source
    watches before it judges them, such as a v2 pair, which is judged once it
    is 30 days old. ``seeding.record_first_seen`` keeps it in step with each
    measurement; ``improve`` and ``accept`` copy it, and ``follow_moves``
    renames its paths. It is written to JSON only when not empty.
    """

    sections: dict[str, dict[str, Entry]]
    graph_rule: int = 0
    boundary_rule: int = BOUNDARY_RULE
    first_seen: dict[str, dict[str, Seen]] = field(
        default_factory=dict[str, dict[str, Seen]]
    )
    identity_origin: str | None = None
    """Git snapshot the retained identities refer to, when known."""
