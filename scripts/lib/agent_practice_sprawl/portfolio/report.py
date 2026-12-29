"""Turn a portfolio snapshot and the weeks before it into proposals and a report.

A snapshot is the JSON object ``scan.scan`` builds. Its lists (``clone_groups``,
``helper_groups``, ``package_candidates``, ``splits``, ``links``, ``history``, ``copied_files``, ``vulnerabilities``)
hold objects with a stable ``id``, so a streak is the number of weeks in a
row an ``id`` was seen. Everything here is pure: it reads dictionaries and
returns values.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.portfolio.copy_proposals import (
    clone_proposals,
    helper_proposals,
)
from agent_practice_sprawl.portfolio.repo_proposals import (
    copied_proposals,
    history_proposals,
    link_proposals,
    package_proposals,
    split_proposals,
    vulnerability_proposals,
)
from agent_practice_sprawl.portfolio.report_notes import (
    LIST_LIMIT,
    capped,
    notes,
    repo_lines,
    skipped_text,
    timing_lines,
    two_repo_copies,
    unavailable_lines,
    unconfirmed_helpers,
)
from agent_practice_sprawl.portfolio.snapshot_fields import Past, rows_of, snapshot_day
from agent_practice_sprawl.portfolio.tools.jsonfields import str_field

if TYPE_CHECKING:
    from collections.abc import Iterable

    from agent_practice_sprawl.portfolio.proposal import Proposal


def proposals(
    current: dict[str, object], snapshots: list[dict[str, object]]
) -> list[Proposal]:
    """Every proposal for ``current``, ready or watching, given earlier ``snapshots``.

    ``snapshots`` are the earlier weeks, newest first. Any dated on or after
    ``current`` (such as an earlier run the same day) are ignored.
    """
    today = snapshot_day(current)
    earlier = [
        s
        for s in snapshots
        if today is not None and (day := snapshot_day(s)) is not None and day < today
    ]
    past = Past(earlier, today)
    return [
        *clone_proposals(current, past),
        *helper_proposals(current, past),
        *package_proposals(current, past),
        *split_proposals(current, past),
        *link_proposals(current),
        *history_proposals(current, earlier),
        *copied_proposals(current),
        *vulnerability_proposals(current),
    ]


def _proposal_block(p: Proposal) -> list[str]:
    lines = [f"### {p.kind}: {p.title}", "", "Evidence:", ""]
    lines.extend(capped([f"- {item}" for item in p.evidence]))
    if p.skipped:
        lines.extend(["", f"Held {p.held} weeks{skipped_text(p.skipped)}."])
    lines.extend(["", f"Next: {p.next_step}.", ""])
    return lines


def _watching_line(p: Proposal) -> str:
    return (
        f"- {p.kind}: {p.title}, watching ({p.held} of {p.needed} weeks"
        f"{skipped_text(p.skipped)}). "
        f"Next, once it holds: {p.next_step}."
    )


def _section(title: str, lines: Iterable[str], empty: str) -> list[str]:
    body = list(lines)
    return [f"## {title}", "", *(body or [empty]), ""]


def render_markdown(current: dict[str, object], found: list[Proposal]) -> str:
    """The weekly report: proposals first, then watching, notes and unavailable tools."""
    ready = [p for p in found if not p.watching]
    watching = [p for p in found if p.watching]
    repos = len(rows_of(current, "repos"))
    lines = [
        f"# Portfolio report, {str_field(current, 'date')}",
        "",
        f"{repos} repos scanned. {len(ready)} proposals, {len(watching)} watching, "
        f"{len(rows_of(current, 'unavailable'))} tool-unavailable items. "
        "Nothing here has been acted on.",
        "",
        "## Proposals",
        "",
    ]
    lines.extend(capped(["\n".join(_proposal_block(p)) for p in ready]))
    if len(ready) > LIST_LIMIT:
        lines.append("")
    if not ready:
        lines.extend(["No proposals this week.", ""])
    lines += _section(
        "Watching", capped([_watching_line(p) for p in watching]), "Nothing."
    )
    lines += _section(
        "Copies between two repos", capped(two_repo_copies(current)), "None."
    )
    lines += _section(
        "Helper names in 3 or more repos, not confirmed",
        capped(unconfirmed_helpers(current)),
        "None.",
    )
    lines += _section("Repos", repo_lines(current), "None.")
    lines += _section("Notes", notes(current), "None.")
    lines += _section("Tool unavailable", unavailable_lines(current), "None.")
    lines += _section("Time per tool", timing_lines(current), "Not recorded.")
    return "\n".join(lines).rstrip() + "\n"
