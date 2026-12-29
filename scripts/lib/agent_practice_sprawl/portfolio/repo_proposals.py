"""Proposals about packages, splits, links, history and known vulnerabilities."""

from __future__ import annotations

from typing import Final

from agent_practice_sprawl.jsonshape import is_list
from agent_practice_sprawl.portfolio.proposal import Proposal
from agent_practice_sprawl.portfolio.snapshot_fields import (
    Past,
    Snapshot,
    line_suffix,
    number_in,
    objects_in,
    rows_of,
    streak_weeks,
    strings_in,
)
from agent_practice_sprawl.portfolio.tools.jsonfields import str_field

PACKAGE_WEEKS: Final = 4
SPLIT_WEEKS: Final = 8
GROWTH_RATIO: Final = 1.2
PACKAGE_NEXT: Final = (
    "run the plan 5 library search first, then promote it inside the repo "
    "with the refactor-into-modules skill"
)
SPLIT_NEXT: Final = (
    "needs the owner's go-ahead; split with git filter-repo or josh, which keep history"
)
LINK_NEXT: Final = (
    "declare the dependency (a package dependency or a documented path) "
    "instead of reaching into the other repo"
)
HISTORY_NEXT: Final = (
    "run git-sizer in the repo and look for large blobs; rewriting history "
    "needs the owner's go-ahead"
)
COPIED_NEXT: Final = (
    "vendor the file under a [growth] vendor folder with its license notice kept, "
    "after the license check allows it, or replace it with the library; "
    "list the holder under [reuse] own_copyright if it is yours"
)
VULNERABILITY_NEXT: Final = (
    "upgrade each package to a release that fixes the advisory, "
    "or patch it, and re-lock"
)


def package_proposals(current: Snapshot, past: Past) -> list[Proposal]:
    found: list[Proposal] = []
    for item in rows_of(current, "package_candidates"):
        ident = str_field(item, "id")
        consumers = ", ".join(
            f"{row[0]} ({row[1]})"
            for row in objects_in(item, "consumers")
            if len(row) > 1
        )
        evidence = (
            f"instability {number_in(item, 'instability')}; imports no other module",
            f"consumers: {consumers}",
            f"own tests: {', '.join(strings_in(item, 'tests'))}",
        )
        title = f"{str_field(item, 'repo')}: module {str_field(item, 'module')} could be a package"
        run = streak_weeks(past.earlier, "package_candidates", ident, past.today)
        found.append(
            Proposal(
                "promote-package",
                ident,
                title,
                evidence,
                PACKAGE_NEXT,
                run.held,
                PACKAGE_WEEKS,
                run.skipped,
            )
        )
    return found


def split_proposals(current: Snapshot, past: Past) -> list[Proposal]:
    found: list[Proposal] = []
    for item in rows_of(current, "splits"):
        ident = str_field(item, "id")
        first, second = ([*strings_in(item, "groups"), "?", "?"])[:2]
        share = number_in(item, "share") or 0.0
        evidence = (
            f"{share:.0%} of commits touch both; "
            f"{int(number_in(item, 'commits_a') or 0)} and "
            f"{int(number_in(item, 'commits_b') or 0)} commits",
            f"differ in: {', '.join(strings_in(item, 'divergences'))}",
        )
        title = f"{str_field(item, 'repo')}: split {first} from {second}"
        run = streak_weeks(past.earlier, "splits", ident, past.today)
        found.append(
            Proposal(
                "split-repo",
                ident,
                title,
                evidence,
                SPLIT_NEXT,
                run.held,
                SPLIT_WEEKS,
                run.skipped,
            )
        )
    return found


def link_proposals(current: Snapshot) -> list[Proposal]:
    found: list[Proposal] = []
    for link in rows_of(current, "links"):
        where = (
            f"{str_field(link, 'repo')}/{str_field(link, 'path')}{line_suffix(link)}"
        )
        outside = " (not a scanned repo)" if link.get("outside") is True else ""
        title = f"{where} reaches into {str_field(link, 'into')}{outside}"
        evidence = (f"{str_field(link, 'kind')} to {str_field(link, 'target')}",)
        found.append(
            Proposal(
                "declare-link", str_field(link, "id"), title, evidence, LINK_NEXT, 1, 1
            )
        )
    return found


def _history_reasons(now: dict[str, object], before: dict[str, object]) -> list[str]:
    reasons: list[str] = []
    concern, was_concern = (
        number_in(now, "max_concern"),
        number_in(before, "max_concern"),
    )
    if concern is not None and was_concern is not None and concern > was_concern:
        reasons.append(f"level of concern rose from {was_concern:g} to {concern:g}")
    size, was_size = number_in(now, "size_bytes"), number_in(before, "size_bytes")
    if size is not None and was_size and size > was_size * GROWTH_RATIO:
        reasons.append(f"history grew {size / was_size - 1:.0%} to {int(size)} bytes")
    return reasons


def history_proposals(current: Snapshot, earlier: list[Snapshot]) -> list[Proposal]:
    if not earlier:
        return []
    before = {str_field(item, "id"): item for item in rows_of(earlier[0], "history")}
    found: list[Proposal] = []
    for item in rows_of(current, "history"):
        ident = str_field(item, "id")
        previous = before.get(ident)
        reasons = _history_reasons(item, previous) if previous is not None else []
        if reasons:
            title = f"{str_field(item, 'repo')}: git history is growing"
            found.append(
                Proposal(
                    "history-growth",
                    ident,
                    title,
                    tuple(reasons),
                    HISTORY_NEXT,
                    1,
                    1,
                )
            )
    return found


def _names(value: object) -> list[str]:
    return [str(v) for v in value] if is_list(value) else []


def _copied_evidence(row: list[object]) -> str:
    parts = [str(row[0]) if row else "?"]
    holders = _names(row[1]) if len(row) > 1 else []
    licenses = _names(row[2]) if len(row) > 2 else []
    if holders:
        parts.append("copyright " + ", ".join(holders))
    if licenses:
        parts.append("license " + ", ".join(licenses))
    return "; ".join(parts)


def copied_proposals(current: Snapshot) -> list[Proposal]:
    found: list[Proposal] = []
    for item in rows_of(current, "copied_files"):
        rows = objects_in(item, "files")
        if not rows:
            continue
        repo = str_field(item, "repo")
        noun = "file carries" if len(rows) == 1 else "files carry"
        title = f"{repo}: {len(rows)} {noun} a third-party copyright line"
        evidence = tuple(_copied_evidence(row) for row in rows)
        found.append(
            Proposal(
                "copied-library-file",
                str_field(item, "id"),
                title,
                evidence,
                COPIED_NEXT,
                1,
                1,
            )
        )
    return found


def _advisory_evidence(row: list[object]) -> str:
    fields = [str(v) for v in row] + [""] * 6
    ecosystem, package, version, ident, summary, source = fields[:6]
    text = f"{package} {version} ({ecosystem}, {source}): {ident}"
    return f"{text}, {summary}" if summary else text


def vulnerability_proposals(current: Snapshot) -> list[Proposal]:
    found: list[Proposal] = []
    for item in rows_of(current, "vulnerabilities"):
        rows = objects_in(item, "advisories")
        noun = "advisory" if len(rows) == 1 else "advisories"
        title = (
            f"{str_field(item, 'repo')}: {len(rows)} known {noun} in locked packages"
        )
        evidence = tuple(_advisory_evidence(row) for row in rows)
        found.append(
            Proposal(
                "vulnerability",
                str_field(item, "id"),
                title,
                evidence,
                VULNERABILITY_NEXT,
                1,
                1,
            )
        )
    return found
