"""Tests for portfolio streaks, proposals and the Markdown report."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.portfolio.report import proposals, render_markdown
from agent_practice_sprawl.portfolio.snapshot_fields import streak

if TYPE_CHECKING:
    from agent_practice_sprawl.portfolio.proposal import Proposal

WEEKS = ("2026-11-23", "2026-11-16", "2026-11-09", "2026-11-02")

LIBRARY = {
    "id": "c0ffee",
    "repos": ["alpha", "beta", "gamma"],
    "members": [
        ["alpha", "lib/shared.py", 1, 20],
        ["beta", "lib/shared.py", 1, 20],
        ["gamma", "lib/shared.py", 1, 20],
    ],
    "lines": 20,
    "fragments": 1,
    "drift": False,
    "stale": False,
}
DRIFTED = {
    "id": "d1f7",
    "repos": ["alpha", "beta"],
    "members": [["alpha", "tool.py", 1, 40], ["beta", "tool.py", 3, 42]],
    "lines": 40,
    "fragments": 1,
    "drift": True,
    "stale": False,
}
PACKAGE = {
    "id": "alpha:util",
    "repo": "alpha",
    "module": "util",
    "instability": 0.0,
    "consumers": [["app", 0.5], ["cli", 1.0]],
    "tests": ["tests/test_util.py"],
}
SPLIT = {
    "id": "alpha:docs|engine",
    "repo": "alpha",
    "groups": ["docs", "engine"],
    "share": 0.05,
    "commits_a": 30,
    "commits_b": 25,
    "divergences": ["toolchain"],
    "shared_deps": None,
}


def snap(date: str, **lists: object) -> dict[str, object]:
    return {"date": date, **lists}


def by_kind(found: list[Proposal], kind: str) -> Proposal:
    (only,) = [p for p in found if p.kind == kind]
    return only


def test_first_run_only_watching() -> None:
    current = snap(
        WEEKS[0],
        clone_groups=[LIBRARY],
        package_candidates=[PACKAGE],
        splits=[SPLIT],
    )
    found = proposals(current, [])
    assert {p.kind for p in found} == {
        "extract-library",
        "promote-package",
        "split-repo",
    }
    assert all(p.watching for p in found)
    assert by_kind(found, "extract-library").held == 1
    report = render_markdown(current, found)
    assert "watching (1 of 4 weeks)" in report
    assert "watching (1 of 8 weeks)" in report
    assert "No proposals this week." in report


def test_fourth_consecutive_week_proposes_library() -> None:
    weeks = [snap(day, clone_groups=[LIBRARY]) for day in WEEKS]
    assert streak(weeks, "clone_groups", "c0ffee") == 4
    library = by_kind(proposals(weeks[0], weeks[1:]), "extract-library")
    assert (library.held, library.needed, library.watching) == (4, 4, False)
    third = by_kind(proposals(weeks[0], weeks[1:3]), "extract-library")
    assert (third.held, third.watching) == (3, True)


def test_gap_week_resets_streak() -> None:
    gap = [
        snap(WEEKS[0], clone_groups=[LIBRARY]),
        snap(WEEKS[1], clone_groups=[]),
        snap(WEEKS[2], clone_groups=[LIBRARY]),
        snap(WEEKS[3], clone_groups=[LIBRARY]),
    ]
    assert streak(gap, "clone_groups", "c0ffee") == 1
    missed = [snap(WEEKS[0], clone_groups=[LIBRARY]), *gap[2:]]
    assert streak(missed, "clone_groups", "c0ffee") == 1
    rerun = [
        snap(WEEKS[0], clone_groups=[LIBRARY]),
        snap("2026-11-20", clone_groups=[LIBRARY]),
        snap(WEEKS[1], clone_groups=[LIBRARY]),
    ]
    assert streak(rerun, "clone_groups", "c0ffee") == 2


def test_drift_proposed_immediately() -> None:
    stale = {**DRIFTED, "id": "57a1e", "drift": False, "stale": True, "lines": 600}
    link = {
        "id": "alpha:run.py:2:beta",
        "repo": "alpha",
        "path": "run.py",
        "line": 2,
        "kind": "sys-path",
        "target": "/w/beta/src",
        "into": "beta",
    }
    current = snap(WEEKS[0], clone_groups=[DRIFTED, stale], links=[link])
    found = proposals(current, [])
    kinds = {p.kind: p for p in found}
    assert set(kinds) == {"sync-drift", "remove-stale-copy", "declare-link"}
    assert not any(p.watching for p in found)
    assert "alpha/tool.py" in " ".join(kinds["sync-drift"].evidence)


def test_history_growth_needs_a_previous_snapshot() -> None:
    def sized(date: str, size: int, concern: float) -> dict[str, object]:
        entry = {"id": "alpha", "repo": "alpha", "size_bytes": size}
        return snap(date, history=[{**entry, "max_concern": concern}])

    assert proposals(sized(WEEKS[0], 9000, 3.0), []) == []
    grown = proposals(sized(WEEKS[0], 1300, 1.0), [sized(WEEKS[1], 1000, 1.0)])
    assert [p.kind for p in grown] == ["history-growth"]
    concern = proposals(sized(WEEKS[0], 1000, 2.0), [sized(WEEKS[1], 1000, 1.0)])
    assert [p.kind for p in concern] == ["history-growth"]
    steady = proposals(sized(WEEKS[0], 1100, 1.0), [sized(WEEKS[1], 1000, 1.0)])
    assert steady == []


def test_confirmed_name_group_and_purpose_group_shown_once() -> None:
    members = [["alpha", "io.py", 3, "write_atomic"], ["beta", "io.py", 5, "wa"]]
    members.append(["gamma", "io.py", 7, "writeAtomic"])
    repos = ["alpha", "beta", "gamma"]
    name = {"id": "name:confirmed:writeatomic", "kind": "name", "key": "writeatomic"}
    purpose = {"id": "purpose:purpose-atomic-write", "kind": "purpose"}
    purpose["key"] = "purpose-atomic-write"
    groups = [
        {**name, "label": "confirmed", "repos": repos, "members": members},
        {**purpose, "label": "confirmed", "repos": repos, "members": members},
    ]
    found = proposals(snap(WEEKS[0], helper_groups=groups), [])
    (library,) = found
    assert library.ident == "purpose:purpose-atomic-write"
    assert "writeatomic" in library.title


def test_report_leads_with_proposals() -> None:
    current = snap(
        WEEKS[0],
        clone_groups=[LIBRARY, DRIFTED],
        splits=[SPLIT],
        unavailable=[
            {"repo": "alpha", "tool": "git-sizer", "error": "git-sizer: not found"},
            {"repo": "beta", "tool": "git-sizer", "error": "git-sizer: not found"},
        ],
        repos=[{"name": "alpha", "mid_rebase": True}, {"name": "beta"}],
        skipped=[{"repo": "gamma", "reason": "source over 100 MB"}],
        unresolved=[
            {"repo": "beta", "path": "x.py", "line": 4, "expression": "ROOT / p"}
        ],
    )
    weeks = [current, *(snap(day, clone_groups=[LIBRARY]) for day in WEEKS[1:])]
    report = render_markdown(current, proposals(current, weeks[1:]))
    headings = [line for line in report.splitlines() if line.startswith("## ")]
    assert headings[0] == "## Proposals"
    assert headings.index("## Watching") < headings.index("## Tool unavailable")
    proposed = report.split("## Watching")[0]
    assert "refactor-into-modules" in proposed
    assert "library search" in proposed
    assert "sync-drift" in proposed
    assert "git filter-repo" in report.split("## Watching")[1]
    assert "owner" in report.split("## Watching")[1]
    unavailable = report.split("## Tool unavailable")[1]
    assert "git-sizer: not found" in unavailable
    assert "alpha, beta" in unavailable
    assert "alpha" in report.split("mid-rebase")[1]
    assert "source over 100 MB" in report
    assert "ROOT / p" in report


def test_unscanned_week_neither_counts_nor_breaks() -> None:
    weeks = [
        snap(WEEKS[0], clone_groups=[LIBRARY]),
        snap(WEEKS[1], clone_groups=[], scanned={"clone_groups": False}),
        snap(WEEKS[2], clone_groups=[LIBRARY], scanned={"clone_groups": True}),
    ]
    assert streak(weeks, "clone_groups", "c0ffee") == 2
    found = proposals(weeks[0], weeks[1:])
    library = by_kind(found, "extract-library")
    assert (library.held, library.skipped) == (2, 1)
    report = render_markdown(weeks[0], found)
    assert "watching (2 of 4 weeks; 1 week skipped because the scan did not run)" in (
        report
    )


def test_streak_counts_iso_weeks() -> None:
    tuesday_then_monday = [
        snap("2026-11-23", clone_groups=[LIBRARY]),
        snap("2026-11-17", clone_groups=[LIBRARY]),
    ]
    assert streak(tuesday_then_monday, "clone_groups", "c0ffee") == 2
    same_week = [
        snap("2026-11-29", clone_groups=[LIBRARY]),
        snap("2026-11-23", clone_groups=[]),
        snap("2026-11-22", clone_groups=[LIBRARY]),
    ]
    assert streak(same_week, "clone_groups", "c0ffee") == 2
    missing_week = [
        snap("2026-11-23", clone_groups=[LIBRARY]),
        snap("2026-11-15", clone_groups=[LIBRARY]),
    ]
    assert streak(missing_week, "clone_groups", "c0ffee") == 1


def test_streak_starts_from_the_current_week() -> None:
    current = snap("2026-11-23", clone_groups=[LIBRARY])
    three_weeks_old = snap("2026-11-02", clone_groups=[LIBRARY])
    assert streak([current, three_weeks_old], "clone_groups", "c0ffee") == 1
    library = by_kind(proposals(current, [three_weeks_old]), "extract-library")
    assert library.held == 1
    assert streak([snap("2026-11-23"), three_weeks_old], "clone_groups", "c0ffee") == 0


def test_same_week_rerun_does_not_add_a_week() -> None:
    thursday = snap("2026-11-26", clone_groups=[LIBRARY])
    tuesday = snap("2026-11-24", clone_groups=[LIBRARY])
    last_week = snap("2026-11-16", clone_groups=[LIBRARY])
    library = by_kind(proposals(thursday, [tuesday, last_week]), "extract-library")
    assert (library.held, library.watching) == (2, True)
    assert "watching (2 of 4 weeks)" in render_markdown(thursday, [library])


def section(report: str, title: str) -> str:
    return report.split(f"## {title}\n")[1].split("\n## ")[0]


def test_repos_section_names_the_clone_read() -> None:
    current = snap(
        WEEKS[0],
        repos=[
            {"name": "story-tool", "path": "/w/story-tool-audit", "clones": 53},
            {"name": "alpha", "path": "/w/alpha", "clones": 1, "mid_rebase": True},
        ],
    )
    repos = section(render_markdown(current, []), "Repos")
    assert "- story-tool: read from story-tool-audit, 53 clones" in repos
    assert "- alpha: read from alpha, 1 clone; mid-rebase or mid-merge" in repos


def test_proposal_blocks_and_unresolved_notes_are_capped() -> None:
    groups = [{**DRIFTED, "id": f"d{n}"} for n in range(30)]
    unresolved = [
        {"repo": "beta", "path": f"x{n}.py", "line": 1, "expression": "p"}
        for n in range(30)
    ]
    current = snap(WEEKS[0], clone_groups=groups, unresolved=unresolved)
    report = render_markdown(current, proposals(current, []))
    ready = section(report, "Proposals")
    assert ready.count("### sync-drift") == 25
    assert "- and 5 more" in ready
    notes = section(report, "Notes")
    assert notes.count("Unresolved link path") == 25
    assert "- and 5 more" in notes


def test_skipped_notes_are_capped() -> None:
    skipped = [
        {"repo": "alpha", "reason": f"file name too long to copy: {n}"}
        for n in range(30)
    ]
    notes = section(render_markdown(snap(WEEKS[0], skipped=skipped), []), "Notes")
    assert notes.count("Left out of the copy scan") == 25
    assert "- and 5 more" in notes


def test_link_outside_the_scanned_repos_says_so() -> None:
    link = {
        "id": "alpha:g:None:gamma",
        "repo": "alpha",
        "path": "g",
        "line": None,
        "kind": "symlink",
        "target": "/w/gamma/src",
        "into": "gamma",
        "outside": True,
    }
    (found,) = proposals(snap(WEEKS[0], links=[link]), [])
    assert found.title == "alpha/g reaches into gamma (not a scanned repo)"


def test_files_scancode_cannot_read_are_a_note_per_repo() -> None:
    unread = {"id": "beta", "repo": "beta", "files": [], "unreadable": 3}
    current = snap(WEEKS[0], copied_files=[unread])
    found = proposals(current, [])
    assert found == []
    report = render_markdown(current, found)
    assert (
        "- ScanCode failed on 3 files in beta in every run that tried; "
        "they are not sent again until ScanCode changes" in report
    )


def test_copied_files_and_advisories_are_proposed_at_once() -> None:
    copied = {
        "id": "alpha",
        "repo": "alpha",
        "files": [
            ["lib/x.py", ["Acme Widgets Inc."], ["MIT"]],
            ["y.py", [], ["GPL-2.0"]],
        ],
    }
    advisory = {
        "id": "alpha",
        "repo": "alpha",
        "advisories": [
            ["PyPI", "jinja2", "3.1.2", "GHSA-h5c8", "sandbox escape", "uv.lock"]
        ],
    }
    current = snap(WEEKS[0], copied_files=[copied], vulnerabilities=[advisory])
    found = proposals(current, [])
    assert not any(p.watching for p in found)
    library = by_kind(found, "copied-library-file")
    assert library.evidence == (
        "lib/x.py; copyright Acme Widgets Inc.; license MIT",
        "y.py; license GPL-2.0",
    )
    assert "vendor" in library.next_step
    vulnerable = by_kind(found, "vulnerability")
    assert vulnerable.evidence == (
        "jinja2 3.1.2 (PyPI, uv.lock): GHSA-h5c8, sandbox escape",
    )
    assert "upgrade" in vulnerable.next_step
    report = render_markdown(current, found)
    assert (
        "### copied-library-file: alpha: 2 files carry a third-party copyright line"
        in report
    )
    assert "### vulnerability: alpha: 1 known advisory" in report
