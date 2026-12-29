"""Proposals from code that several repos copy or rewrite."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.portfolio.proposal import Proposal
from agent_practice_sprawl.portfolio.snapshot_fields import (
    Past,
    Snapshot,
    number_in,
    objects_in,
    repos_text,
    rows_of,
    streak_weeks,
    strings_in,
)
from agent_practice_sprawl.portfolio.tools.jsonfields import str_field

if TYPE_CHECKING:
    from collections.abc import Sequence
LIBRARY_WEEKS: Final = 4
LIBRARY_REPOS: Final = 3

LIBRARY_NEXT: Final = (
    "run the plan 5 library search first (the stdlib or an existing library "
    "beats a new toolkit), then extract with the refactor-into-modules skill"
)
DRIFT_NEXT: Final = (
    "diff the copies and bring the older one up to date, "
    "or extract them (refactor-into-modules)"
)
STALE_NEXT: Final = (
    "check the untouched copy is still used; delete it or import the live copy"
)


def member_text(row: Sequence[object]) -> str:
    """``repo/path:start-end`` for a clone member, ``repo/path:line`` for a helper."""
    repo, path, start = (str(row[i]) if len(row) > i else "?" for i in range(3))
    end = f"-{row[3]}" if len(row) > 3 and isinstance(row[3], int) else ""
    return f"{repo}/{path}:{start}{end}"


def _clone_evidence(group: dict[str, object]) -> tuple[str, ...]:
    lines = number_in(group, "lines") or 0
    fragments = number_in(group, "fragments") or 1
    head = f"{int(lines)} copied lines in {int(fragments)} block(s)"
    return (head, *(member_text(row) for row in objects_in(group, "members")))


def clone_proposals(current: Snapshot, past: Past) -> list[Proposal]:
    found: list[Proposal] = []
    for group in rows_of(current, "clone_groups"):
        ident, evidence = str_field(group, "id"), _clone_evidence(group)
        where = repos_text(group)
        if len(strings_in(group, "repos")) >= LIBRARY_REPOS:
            run = streak_weeks(past.earlier, "clone_groups", ident, past.today)
            found.append(
                Proposal(
                    "extract-library",
                    ident,
                    f"code copied into {where}",
                    evidence,
                    LIBRARY_NEXT,
                    run.held,
                    LIBRARY_WEEKS,
                    run.skipped,
                )
            )
        if group.get("drift") is True:
            title = f"copies in {where} drifted: one changed in 30 days, one did not"
            found.append(
                Proposal("sync-drift", ident, title, evidence, DRIFT_NEXT, 1, 1)
            )
        if group.get("stale") is True:
            title = f"copy in {where} untouched for 90 days"
            found.append(
                Proposal("remove-stale-copy", ident, title, evidence, STALE_NEXT, 1, 1)
            )
    return found


def _member_set(group: dict[str, object]) -> frozenset[str]:
    return frozenset(member_text(row) for row in objects_in(group, "members"))


@dataclass(frozen=True)
class _Helper:
    group: dict[str, object]
    names: tuple[str, ...]
    """Names of confirmed name groups with the same members, shown with it."""


def _shown_helpers(snapshot: Snapshot) -> list[_Helper]:
    """Confirmed helper groups; a name group with a purpose group's members is folded into it."""
    confirmed = [
        g
        for g in rows_of(snapshot, "helper_groups")
        if str_field(g, "label") == "confirmed"
    ]
    purpose_sets = {
        _member_set(g) for g in confirmed if str_field(g, "kind") == "purpose"
    }
    twins: dict[frozenset[str], list[str]] = {}
    shown: list[dict[str, object]] = []
    for group in confirmed:
        members = _member_set(group)
        if str_field(group, "kind") == "name" and members in purpose_sets:
            twins.setdefault(members, []).append(str_field(group, "key"))
        else:
            shown.append(group)
    return [_Helper(g, tuple(twins.get(_member_set(g), ()))) for g in shown]


def helper_proposals(current: Snapshot, past: Past) -> list[Proposal]:
    found: list[Proposal] = []
    for helper in _shown_helpers(current):
        group = helper.group
        ident = str_field(group, "id")
        also = f" (also named {', '.join(helper.names)})" if helper.names else ""
        title = (
            f"helper {str_field(group, 'key')}{also} rewritten in {repos_text(group)}"
        )
        rows = objects_in(group, "members")
        evidence = (
            f"purpose rules: {', '.join(strings_in(group, 'purposes')) or 'none'}",
            *(f"{member_text(row)} {row[3] if len(row) > 3 else ''}" for row in rows),
        )
        run = streak_weeks(past.earlier, "helper_groups", ident, past.today)
        found.append(
            Proposal(
                "extract-library",
                ident,
                title,
                evidence,
                LIBRARY_NEXT,
                run.held,
                LIBRARY_WEEKS,
                run.skipped,
            )
        )
    return found
