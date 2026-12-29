"""Turn a portfolio snapshot and the weeks before it into proposals and a report.

A snapshot is the JSON object ``scan.scan`` builds. Its lists (``clone_groups``,
``helper_groups``, ``package_candidates``, ``splits``, ``links``, ``history``, ``copied_files``, ``vulnerabilities``)
hold objects with a stable ``id``, so a streak is the number of weeks in a
row an ``id`` was seen. Everything here is pure: it reads dictionaries and
returns values.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.portfolio.tools.jsonfields import str_field

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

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
type Snapshot = dict[str, object]

WEEK_DAYS: Final = 7
LIBRARY_WEEKS: Final = 4
PACKAGE_WEEKS: Final = 4
SPLIT_WEEKS: Final = 8
LIBRARY_REPOS: Final = 3
GROWTH_RATIO: Final = 1.2
LIST_LIMIT: Final = 25

LIBRARY_NEXT: Final = (
    "run the plan 5 library search first (the stdlib or an existing library "
    "beats a new toolkit), then extract with the refactor-into-modules skill"
)
PACKAGE_NEXT: Final = (
    "run the plan 5 library search first, then promote it inside the repo "
    "with the refactor-into-modules skill"
)
SPLIT_NEXT: Final = (
    "needs the owner's go-ahead; split with git filter-repo or josh, which keep history"
)
DRIFT_NEXT: Final = (
    "diff the copies and bring the older one up to date, "
    "or extract them (refactor-into-modules)"
)
STALE_NEXT: Final = (
    "check the untouched copy is still used; delete it or import the live copy"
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


def _items(snapshot: Snapshot, key: str) -> list[dict[str, object]]:
    value = snapshot.get(key)
    return [item for item in value if is_object(item)] if is_list(value) else []


def _num(item: dict[str, object], key: str) -> float | None:
    value = item.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _strs(item: dict[str, object], key: str) -> list[str]:
    value = item.get(key)
    return [str(v) for v in value] if is_list(value) else []


def _rows(item: dict[str, object], key: str) -> list[list[object]]:
    value = item.get(key)
    return [row for row in value if is_list(row)] if is_list(value) else []


def _day(snapshot: Snapshot) -> date | None:
    try:
        return date.fromisoformat(str_field(snapshot, "date"))
    except ValueError:
        return None


def _has(snapshot: Snapshot, key: str, ident: str) -> bool:
    return any(item.get("id") == ident for item in _items(snapshot, key))


def _scanned(snapshot: Snapshot, key: str) -> bool:
    """False only when the snapshot says the scan behind ``key`` did not run."""
    scanned = snapshot.get("scanned")
    return not is_object(scanned) or scanned.get(key) is not False


def _monday(day: date) -> date:
    year, week, _ = day.isocalendar()
    return date.fromisocalendar(year, week, 1)


@dataclass(frozen=True)
class Streak:
    held: int
    """ISO weeks in a row that held the item, the current week included."""
    skipped: int
    """ISO weeks inside the run whose scan did not run; they neither count nor break it."""


def streak_weeks(
    earlier: Sequence[Snapshot], key: str, ident: str, today: date | None
) -> Streak:
    """Count the current ISO week, then walk ``earlier`` snapshots newest first.

    The current run holds the item, so its week is week 1. Earlier snapshots
    in the current week, or in a week already seen, are ignored: the newest
    snapshot of a week decides it. The walk starts from the current week's
    Monday, so the week right before it must be present. A week whose
    snapshot says the ``key`` scan did not run is skipped: it neither counts
    nor breaks. The walk stops at a snapshot without a date, a scanned week
    without ``ident``, or a missing ISO week. Without ``today`` only the
    current week counts.
    """
    if today is None:
        return Streak(1, 0)
    held, skipped = 1, 0
    newer = _monday(today)
    for snapshot in earlier:
        day = _day(snapshot)
        if day is None:
            break
        monday = _monday(day)
        if monday >= newer:
            continue
        if (newer - monday).days != WEEK_DAYS:
            break
        newer = monday
        if not _scanned(snapshot, key):
            skipped += 1
        elif _has(snapshot, key, ident):
            held += 1
        else:
            break
    return Streak(held, skipped)


def streak(snapshots: list[dict[str, object]], key: str, ident: str) -> int:
    """The ISO weeks in a row, newest first, whose snapshots hold ``ident`` under ``key``.

    ``snapshots[0]`` is the current run; 0 when it does not hold ``ident``.
    See ``streak_weeks`` for the rules.
    """
    if not snapshots or not _has(snapshots[0], key, ident):
        return 0
    return streak_weeks(snapshots[1:], key, ident, _day(snapshots[0])).held


@dataclass(frozen=True)
class _Past:
    earlier: list[Snapshot]
    """Snapshots dated before the current run, newest first."""
    today: date | None


def _member_text(row: Sequence[object]) -> str:
    """``repo/path:start-end`` for a clone member, ``repo/path:line`` for a helper."""
    repo, path, start = (str(row[i]) if len(row) > i else "?" for i in range(3))
    end = f"-{row[3]}" if len(row) > 3 and isinstance(row[3], int) else ""
    return f"{repo}/{path}:{start}{end}"


def _clone_evidence(group: dict[str, object]) -> tuple[str, ...]:
    lines = _num(group, "lines") or 0
    fragments = _num(group, "fragments") or 1
    head = f"{int(lines)} copied lines in {int(fragments)} block(s)"
    return (head, *(_member_text(row) for row in _rows(group, "members")))


def _repos_text(item: dict[str, object]) -> str:
    return ", ".join(_strs(item, "repos"))


def _clone_proposals(current: Snapshot, past: _Past) -> list[Proposal]:
    found: list[Proposal] = []
    for group in _items(current, "clone_groups"):
        ident, evidence = str_field(group, "id"), _clone_evidence(group)
        where = _repos_text(group)
        if len(_strs(group, "repos")) >= LIBRARY_REPOS:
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
    return frozenset(_member_text(row) for row in _rows(group, "members"))


@dataclass(frozen=True)
class _Helper:
    group: dict[str, object]
    names: tuple[str, ...]
    """Names of confirmed name groups with the same members, shown with it."""


def _shown_helpers(snapshot: Snapshot) -> list[_Helper]:
    """Confirmed helper groups; a name group with a purpose group's members is folded into it."""
    confirmed = [
        g
        for g in _items(snapshot, "helper_groups")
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


def _helper_proposals(current: Snapshot, past: _Past) -> list[Proposal]:
    found: list[Proposal] = []
    for helper in _shown_helpers(current):
        group = helper.group
        ident = str_field(group, "id")
        also = f" (also named {', '.join(helper.names)})" if helper.names else ""
        title = (
            f"helper {str_field(group, 'key')}{also} rewritten in {_repos_text(group)}"
        )
        rows = _rows(group, "members")
        evidence = (
            f"purpose rules: {', '.join(_strs(group, 'purposes')) or 'none'}",
            *(f"{_member_text(row)} {row[3] if len(row) > 3 else ''}" for row in rows),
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


def _package_proposals(current: Snapshot, past: _Past) -> list[Proposal]:
    found: list[Proposal] = []
    for item in _items(current, "package_candidates"):
        ident = str_field(item, "id")
        consumers = ", ".join(
            f"{row[0]} ({row[1]})" for row in _rows(item, "consumers") if len(row) > 1
        )
        evidence = (
            f"instability {_num(item, 'instability')}; imports no other module",
            f"consumers: {consumers}",
            f"own tests: {', '.join(_strs(item, 'tests'))}",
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


def _split_proposals(current: Snapshot, past: _Past) -> list[Proposal]:
    found: list[Proposal] = []
    for item in _items(current, "splits"):
        ident = str_field(item, "id")
        first, second = ([*_strs(item, "groups"), "?", "?"])[:2]
        share = _num(item, "share") or 0.0
        evidence = (
            f"{share:.0%} of commits touch both; "
            f"{int(_num(item, 'commits_a') or 0)} and "
            f"{int(_num(item, 'commits_b') or 0)} commits",
            f"differ in: {', '.join(_strs(item, 'divergences'))}",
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


def _line_suffix(item: dict[str, object]) -> str:
    line = item.get("line")
    return f":{line}" if isinstance(line, int) else ""


def _link_proposals(current: Snapshot) -> list[Proposal]:
    found: list[Proposal] = []
    for link in _items(current, "links"):
        where = (
            f"{str_field(link, 'repo')}/{str_field(link, 'path')}{_line_suffix(link)}"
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
    concern, was_concern = _num(now, "max_concern"), _num(before, "max_concern")
    if concern is not None and was_concern is not None and concern > was_concern:
        reasons.append(f"level of concern rose from {was_concern:g} to {concern:g}")
    size, was_size = _num(now, "size_bytes"), _num(before, "size_bytes")
    if size is not None and was_size and size > was_size * GROWTH_RATIO:
        reasons.append(f"history grew {size / was_size - 1:.0%} to {int(size)} bytes")
    return reasons


def _history_proposals(current: Snapshot, earlier: list[Snapshot]) -> list[Proposal]:
    if not earlier:
        return []
    before = {str_field(item, "id"): item for item in _items(earlier[0], "history")}
    found: list[Proposal] = []
    for item in _items(current, "history"):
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


def _copied_proposals(current: Snapshot) -> list[Proposal]:
    found: list[Proposal] = []
    for item in _items(current, "copied_files"):
        rows = _rows(item, "files")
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


def _vulnerability_proposals(current: Snapshot) -> list[Proposal]:
    found: list[Proposal] = []
    for item in _items(current, "vulnerabilities"):
        rows = _rows(item, "advisories")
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


def proposals(
    current: dict[str, object], snapshots: list[dict[str, object]]
) -> list[Proposal]:
    """Every proposal for ``current``, ready or watching, given earlier ``snapshots``.

    ``snapshots`` are the earlier weeks, newest first. Any dated on or after
    ``current`` (such as an earlier run the same day) are ignored.
    """
    today = _day(current)
    earlier = [
        s
        for s in snapshots
        if today is not None and (day := _day(s)) is not None and day < today
    ]
    past = _Past(earlier, today)
    return [
        *_clone_proposals(current, past),
        *_helper_proposals(current, past),
        *_package_proposals(current, past),
        *_split_proposals(current, past),
        *_link_proposals(current),
        *_history_proposals(current, earlier),
        *_copied_proposals(current),
        *_vulnerability_proposals(current),
    ]


def _capped(lines: list[str]) -> list[str]:
    if len(lines) <= LIST_LIMIT:
        return lines
    return [*lines[:LIST_LIMIT], f"- and {len(lines) - LIST_LIMIT} more"]


def _proposal_block(p: Proposal) -> list[str]:
    lines = [f"### {p.kind}: {p.title}", "", "Evidence:", ""]
    lines.extend(_capped([f"- {item}" for item in p.evidence]))
    if p.skipped:
        lines.extend(["", f"Held {p.held} weeks{_skipped_text(p.skipped)}."])
    lines.extend(["", f"Next: {p.next_step}.", ""])
    return lines


def _skipped_text(skipped: int) -> str:
    if not skipped:
        return ""
    weeks = "week" if skipped == 1 else "weeks"
    return f"; {skipped} {weeks} skipped because the scan did not run"


def _watching_line(p: Proposal) -> str:
    return (
        f"- {p.kind}: {p.title}, watching ({p.held} of {p.needed} weeks"
        f"{_skipped_text(p.skipped)}). "
        f"Next, once it holds: {p.next_step}."
    )


def _unavailable_lines(snapshot: Snapshot) -> list[str]:
    """One line per tool and error, naming every repo it hit."""
    grouped: dict[tuple[str, str], list[str]] = {}
    for item in _items(snapshot, "unavailable"):
        key = (str_field(item, "tool"), str_field(item, "error"))
        grouped.setdefault(key, []).append(str_field(item, "repo"))
    return [
        f"- {tool} ({', '.join(repos)}): {error}"
        for (tool, error), repos in sorted(grouped.items())
    ]


def _two_repo_copies(snapshot: Snapshot) -> list[str]:
    return [
        f"- {_repos_text(g)}: {int(_num(g, 'lines') or 0)} lines, "
        f"{', '.join(_member_text(row) for row in _rows(g, 'members'))}"
        for g in _items(snapshot, "clone_groups")
        if len(_strs(g, "repos")) < LIBRARY_REPOS
    ]


def _unconfirmed_helpers(snapshot: Snapshot) -> list[str]:
    return [
        f"- {str_field(g, 'key')}: {_repos_text(g)}"
        for g in _items(snapshot, "helper_groups")
        if str_field(g, "label") == "name-only"
    ]


def _repo_lines(snapshot: Snapshot) -> list[str]:
    """One line per repo: its stable name, the clone read, and the clones collapsed."""
    lines: list[str] = []
    for repo in _items(snapshot, "repos"):
        read = PurePosixPath(str_field(repo, "path")).name or "?"
        count = int(_num(repo, "clones") or 1)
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
    for item in _items(snapshot, "copied_files"):
        count = int(_num(item, "unreadable") or 0)
        if count:
            noun = "file" if count == 1 else "files"
            lines.append(
                f"- ScanCode failed on {count} {noun} in {str_field(item, 'repo')} "
                "in every run that tried; they are not sent again until "
                "ScanCode changes"
            )
    return lines


def _notes(snapshot: Snapshot) -> list[str]:
    notes = _capped(
        [
            f"- Left out of the copy scan: {str_field(s, 'repo')}: {str_field(s, 'reason')}"
            for s in _items(snapshot, "skipped")
        ]
    )
    if snapshot.get("vulnerability_lookup") is False:
        notes.append("- vulnerability lookup turned off in portfolio.toml")
    notes.extend(_capped(_unreadable_lines(snapshot)))
    notes.extend(
        _capped(
            [
                f"- Unresolved link path in {str_field(u, 'repo')}/{str_field(u, 'path')}"
                f"{_line_suffix(u)}: `{str_field(u, 'expression')}`"
                for u in _items(snapshot, "unresolved")
            ]
        )
    )
    return notes


def _timing_lines(snapshot: Snapshot) -> list[str]:
    timings = snapshot.get("timings")
    if not is_object(timings):
        return []
    return [
        f"- {name}: {seconds:.1f} s"
        for name, seconds in timings.items()
        if isinstance(seconds, (int, float))
    ]


def _section(title: str, lines: Iterable[str], empty: str) -> list[str]:
    body = list(lines)
    return [f"## {title}", "", *(body or [empty]), ""]


def render_markdown(current: dict[str, object], found: list[Proposal]) -> str:
    """The weekly report: proposals first, then watching, notes and unavailable tools."""
    ready = [p for p in found if not p.watching]
    watching = [p for p in found if p.watching]
    repos = len(_items(current, "repos"))
    lines = [
        f"# Portfolio report, {str_field(current, 'date')}",
        "",
        f"{repos} repos scanned. {len(ready)} proposals, {len(watching)} watching, "
        f"{len(_items(current, 'unavailable'))} tool-unavailable items. "
        "Nothing here has been acted on.",
        "",
        "## Proposals",
        "",
    ]
    lines.extend(_capped(["\n".join(_proposal_block(p)) for p in ready]))
    if len(ready) > LIST_LIMIT:
        lines.append("")
    if not ready:
        lines.extend(["No proposals this week.", ""])
    lines += _section(
        "Watching", _capped([_watching_line(p) for p in watching]), "Nothing."
    )
    lines += _section(
        "Copies between two repos", _capped(_two_repo_copies(current)), "None."
    )
    lines += _section(
        "Helper names in 3 or more repos, not confirmed",
        _capped(_unconfirmed_helpers(current)),
        "None.",
    )
    lines += _section("Repos", _repo_lines(current), "None.")
    lines += _section("Notes", _notes(current), "None.")
    lines += _section("Tool unavailable", _unavailable_lines(current), "None.")
    lines += _section("Time per tool", _timing_lines(current), "Not recorded.")
    return "\n".join(lines).rstrip() + "\n"
