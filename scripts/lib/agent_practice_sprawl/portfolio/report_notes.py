"""The tables and notes under the proposals: repos, timings, and what could not be read."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Final

from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.portfolio.copy_proposals import LIBRARY_REPOS, member_text
from agent_practice_sprawl.portfolio.snapshot_fields import (
    Snapshot,
    line_suffix,
    number_in,
    objects_in,
    repos_text,
    rows_of,
    strings_in,
)
from agent_practice_sprawl.portfolio.tools.jsonfields import str_field

LIST_LIMIT: Final = 25


def capped(lines: list[str]) -> list[str]:
    if len(lines) <= LIST_LIMIT:
        return lines
    return [*lines[:LIST_LIMIT], f"- and {len(lines) - LIST_LIMIT} more"]


def skipped_text(skipped: int) -> str:
    if not skipped:
        return ""
    weeks = "week" if skipped == 1 else "weeks"
    return f"; {skipped} {weeks} skipped because the scan did not run"


def unavailable_lines(snapshot: Snapshot) -> list[str]:
    """One line per tool and error, naming every repo it hit."""
    grouped: dict[tuple[str, str], list[str]] = {}
    for item in rows_of(snapshot, "unavailable"):
        key = (str_field(item, "tool"), str_field(item, "error"))
        grouped.setdefault(key, []).append(str_field(item, "repo"))
    return [
        f"- {tool} ({', '.join(repos)}): {error}"
        for (tool, error), repos in sorted(grouped.items())
    ]


def two_repo_copies(snapshot: Snapshot) -> list[str]:
    return [
        f"- {repos_text(g)}: {int(number_in(g, 'lines') or 0)} lines, "
        f"{', '.join(member_text(row) for row in objects_in(g, 'members'))}"
        for g in rows_of(snapshot, "clone_groups")
        if len(strings_in(g, "repos")) < LIBRARY_REPOS
    ]


def unconfirmed_helpers(snapshot: Snapshot) -> list[str]:
    return [
        f"- {str_field(g, 'key')}: {repos_text(g)}"
        for g in rows_of(snapshot, "helper_groups")
        if str_field(g, "label") == "name-only"
    ]


def repo_lines(snapshot: Snapshot) -> list[str]:
    """One line per repo: its stable name, the clone read, and the clones collapsed."""
    lines: list[str] = []
    for repo in rows_of(snapshot, "repos"):
        read = PurePosixPath(str_field(repo, "path")).name or "?"
        count = int(number_in(repo, "clones") or 1)
        clones = f"{count} clone" if count == 1 else f"{count} clones"
        rebasing = (
            "; mid-rebase or mid-merge, read at HEAD" if repo.get("mid_rebase") else ""
        )
        lines.append(
            f"- {str_field(repo, 'name')}: read from {read}, {clones}{rebasing}"
        )
    return lines


def _unreadable_lines(snapshot: Snapshot) -> list[str]:
    """One line per repo with files ScanCode failed on in every run it tried."""
    lines: list[str] = []
    for item in rows_of(snapshot, "copied_files"):
        count = int(number_in(item, "unreadable") or 0)
        if count:
            noun = "file" if count == 1 else "files"
            lines.append(
                f"- ScanCode failed on {count} {noun} in {str_field(item, 'repo')} "
                "in every run that tried; they are not sent again until "
                "ScanCode changes"
            )
    return lines


def notes(snapshot: Snapshot) -> list[str]:
    notes = capped(
        [
            f"- Left out of the copy scan: {str_field(s, 'repo')}: {str_field(s, 'reason')}"
            for s in rows_of(snapshot, "skipped")
        ]
    )
    if snapshot.get("vulnerability_lookup") is False:
        notes.append("- vulnerability lookup turned off in portfolio.toml")
    notes.extend(capped(_unreadable_lines(snapshot)))
    notes.extend(
        capped(
            [
                f"- Unresolved link path in {str_field(u, 'repo')}/{str_field(u, 'path')}"
                f"{line_suffix(u)}: `{str_field(u, 'expression')}`"
                for u in rows_of(snapshot, "unresolved")
            ]
        )
    )
    return notes


def timing_lines(snapshot: Snapshot) -> list[str]:
    timings = snapshot.get("timings")
    if not is_object(timings):
        return []
    return [
        f"- {name}: {seconds:.1f} s"
        for name, seconds in timings.items()
        if isinstance(seconds, (int, float))
    ]
