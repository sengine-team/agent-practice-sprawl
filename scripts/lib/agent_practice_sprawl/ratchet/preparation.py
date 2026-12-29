"""Bring a loaded baseline up to the current tree before a check reads it."""

from __future__ import annotations

import datetime
from dataclasses import replace
from typing import TYPE_CHECKING

from agent_practice_sprawl.checks.unparsed import keep_unparsed_after_moves
from agent_practice_sprawl.findings import Finding, judged_sections
from agent_practice_sprawl.ratchet.carry import follow_moves
from agent_practice_sprawl.ratchet.moved_consumers import Traced, trace, with_consumers
from agent_practice_sprawl.ratchet.moved_edges import edge_importers
from agent_practice_sprawl.ratchet.moves import (
    MOVES_NOTES,
    OUT_OF_TIME,
    moves_since_baseline,
)
from agent_practice_sprawl.ratchet.renames import SKIPPED_DETAIL
from agent_practice_sprawl.ratchet.seeding import (
    FIRST_CHARTER,
    record_first_seen,
    seed_baseline,
)
from agent_practice_sprawl.readers.gitcalls import Deadline
from agent_practice_sprawl.scope import CONSUMER_SECTION

if TYPE_CHECKING:
    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config import Config, Target
    from agent_practice_sprawl.records import Measurement


def prepared_baseline(
    target: Target,
    loaded: Baseline,
    m: Measurement,
    cfg: Config,
    *,
    saved: bool = True,
) -> tuple[Baseline, list[Finding], bool]:
    """Follow moves since the baseline's commit, seed unjudged sections and new
    modules, then record first sightings."""
    root, deadline = target.app_root, Deadline()
    moves = moves_since_baseline(
        root,
        cfg,
        identity_origin=loaded.identity_origin,
        deadline=deadline,
        state_root=target.state_root,
    )
    traced = trace(root, moves, cfg, edge_importers(m.extra), deadline)
    notes = list(moves.notes)
    if deadline.ran_out and OUT_OF_TIME not in notes:
        traced = Traced({}, {})
        notes.append(OUT_OF_TIME)
    if notes:
        m.extra[MOVES_NOTES] = notes
    moved = follow_moves(loaded, m, moves.renames, traced=traced.edges)
    moved = with_consumers(moved, traced.consumers, moves.before)
    keep_unparsed_after_moves(m, moved, cfg)
    seeded, findings = seed_baseline(moved, m, cfg)
    findings = [_unsaved_seed(f, saved=saved) for f in findings]
    if moves.skipped:
        findings.append(Finding("moves", "renames", SKIPPED_DETAIL, "warn"))
    traced_sections = {s for s in ("edges", CONSUMER_SECTION) if loaded.sections.get(s)}
    normalized = (
        not notes
        and not moves.skipped
        and (moves.commit != "HEAD" or loaded.identity_origin is None)
        and traced_sections <= judged_sections(m)
    )
    return record_first_seen(seeded, m, datetime.date.today()), findings, normalized


def _unsaved_seed(f: Finding, *, saved: bool) -> Finding:
    """Say that a read-only check did not record what it seeded in memory.

    Until it is recorded, each run seeds again, so nothing in it is judged. A
    first-charter re-seed fails: it would accept new crossings every time.
    """
    if saved:
        return f
    detail = f"{f.detail}; not saved: run update or check --update to record it"
    severity = "fail" if f.detail.startswith(FIRST_CHARTER) else f.severity
    return replace(f, detail=detail, severity=severity)
