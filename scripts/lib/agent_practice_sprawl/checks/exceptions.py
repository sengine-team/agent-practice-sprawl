"""Dated import exceptions: crossing imports kept on purpose (owner decision 53).

Each ``[[exception]]`` names one ``edges`` id, so its finding is not new. The
section ``exceptions`` holds each one under its edge id, valued 1, and is
always seeded empty, so an exception fails until someone accepts it and the
set can only shrink. Swapping a stale exception for a new edge fails too.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    import datetime
    from collections.abc import Sequence

    from agent_practice_sprawl.baseline import Counts
    from agent_practice_sprawl.config import Config

EXCEPTION_SECTION: Final = "exceptions"
EXCEPTION_NOTES: Final = "exception-notes"


def exception_counts(cfg: Config) -> tuple[Counts, dict[str, object]]:
    """The ``exceptions`` section, by edge id, and the ``INFO`` note with the count."""
    count = len(cfg.exceptions)
    if not count:
        return {}, {}
    oldest = min(item.since for item in cfg.exceptions).isoformat()
    noun = "exception" if count == 1 else "exceptions"
    note = f"exceptions: {count} dated import {noun}, oldest {oldest}"
    return {EXCEPTION_SECTION: dict.fromkeys(edges(cfg), 1)}, {EXCEPTION_NOTES: [note]}


def edges(cfg: Config) -> list[str]:
    """The edge id each ``[[exception]]`` names."""
    return [item.edge for item in cfg.exceptions]


def proposed_exceptions(
    edges: Sequence[str],
    reason: str,
    today: datetime.date,
    expires: datetime.date | None = None,
) -> str:
    """``[[exception]]`` TOML for ``edges``, for the accountable overseer to review."""
    exp = "" if expires is None else f"expires = {expires.isoformat()}\n"
    return "".join(
        f"\n[[exception]]\nedge = {json.dumps(edge)}\n"
        f"reason = {json.dumps(reason)}\nsince = {today.isoformat()}\n{exp}"
        for edge in edges
    )
