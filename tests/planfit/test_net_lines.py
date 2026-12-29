"""Net lines over the plan's files between two commits, on a temporary repo."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.planfit import ReconcileError, reconcile
from agent_practice_sprawl.planfit.commits import config_at
from agent_practice_sprawl.planfit.measure import changed_lines, net_lines
from planfit_repo import Repo, module

if TYPE_CHECKING:
    from pathlib import Path

TOML = (
    '[growth]\nsource = ["**"]\ntests = ["tests/**"]\n'
    + module("app", '"src/app/**"', '"tests/app/**"')
    + module("other", '"src/other/**"')
    + module("tests", "", '"tests/**"')
)
PLAN = """# P

## Units

| id | title | modules | depends_on | skeleton | check | config_writes |
| --- | --- | --- | --- | --- | --- | --- |
| U1 | t | app | | | `just test` | |

## Sprawl budget impact

| Module | Planned new lines |
| --- | --- |
| app | 4 |
| other | 1 |

## Complexity budget

| Item | Budget | Planned | Over by | Reason |
| --- | --- | --- | --- | --- |
| New modules or packages | 6 | 0 | 0 | r |
| New external services or daemons | 0 | 0 | 0 | r |
| New protocols or wire formats | 0 | 0 | 0 | r |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | r |
| New lines | 900 | 4 | 0 | r |
"""


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path)


def _land(repo: Repo) -> tuple[str, str]:
    repo.write("agent-practice-sprawl.toml", TOML)
    repo.write("src/app/a.py", "x = 1\n")
    repo.write("docs/plans/p.md", PLAN)
    base = repo.commit()
    repo.write("src/app/a.py", "x = 1\ny = 2\nz = 3\n")
    repo.write("tests/app/test_a.py", "def test_a() -> None:\n    pass\n")
    repo.write("src/other/o.py", "o = 1\no = 2\no = 3\n")
    repo.write("docs/notes.md", "one\ntwo\nthree\nfour\nfive\n")
    return base, repo.commit()


def test_test_files_count_docs_and_unplanned_modules_do_not(repo: Repo) -> None:
    base, head = _land(repo)
    stats = changed_lines(repo.root, base, head)
    total, per = net_lines(config_at(repo.root, head), stats, {"app"})
    assert total == 4
    assert per == {"app": 4, "other": 3, "tests": 0}


def test_rename_counts_only_edited_lines(repo: Repo) -> None:
    body = "".join(f"v{i} = {i}\n" for i in range(20))
    repo.write("agent-practice-sprawl.toml", TOML)
    repo.write("src/app/a.py", body)
    base = repo.commit()
    _ = repo.git("mv", "src/app/a.py", "src/app/b.py")
    repo.write("src/app/b.py", body + "w = 1\nw = 2\n")
    head = repo.commit()
    assert changed_lines(repo.root, base, head) == [("src/app/b.py", 2, 0)]


def test_reconcile_compares_every_row(repo: Repo) -> None:
    base, head = _land(repo)
    report = reconcile(repo.root, "docs/plans/p.md", base)
    states = {row.item: (row.measured, row.state) for row in report.rows}
    assert states["new lines"] == (4, "ok")
    assert states["impact app"] == (4, "ok")
    assert states["impact other"] == (3, "over")
    assert (report.head, report.result) == (head, "over")


def test_head_other_than_the_checkout_is_refused(repo: Repo) -> None:
    base, _ = _land(repo)
    with pytest.raises(ReconcileError, match="checked-out"):
        _ = reconcile(repo.root, "docs/plans/p.md", base, base)


def test_bad_revision_and_missing_plan_raise(repo: Repo) -> None:
    base, _ = _land(repo)
    with pytest.raises(ReconcileError):
        _ = reconcile(repo.root, "docs/plans/p.md", "no-such-rev")
    with pytest.raises(ReconcileError):
        _ = reconcile(repo.root, "docs/plans/missing.md", base)


def test_toml_missing_at_base_raises(repo: Repo) -> None:
    repo.write("README", "r\n")
    base = repo.commit()
    _ = _land(repo)
    with pytest.raises(ReconcileError, match=r"agent-practice-sprawl\.toml"):
        _ = reconcile(repo.root, "docs/plans/p.md", base)


def test_binary_files_and_tabs_in_paths(repo: Repo) -> None:
    base, _ = _land(repo)
    _ = (repo.root / "src/app/blob.bin").write_bytes(b"\0\1\2")
    repo.write("src/app/t\tab.py", "a = 1\n")
    head = repo.commit()
    stats = changed_lines(repo.root, base, head)
    assert ("src/app/t\tab.py", 1, 0) in stats
    assert all(not path.endswith(".bin") for path, _, _ in stats)


def test_blank_lines_count_zero_as_check_counts(repo: Repo) -> None:
    repo.write("agent-practice-sprawl.toml", TOML)
    repo.write("src/app/a.py", "x = 1\n\ny = 2\n")
    base = repo.commit()
    repo.write("src/app/a.py", "x = 1\n\n\n   \n\t\ny = 2\n")
    repo.write("src/app/c.py", "\n\nc = 1")
    head = repo.commit()
    assert changed_lines(repo.root, base, head) == [
        ("src/app/a.py", 0, 0),
        ("src/app/c.py", 1, 0),
    ]


def test_deleted_files_and_dash_lines_count_at_their_base_path(repo: Repo) -> None:
    repo.write("agent-practice-sprawl.toml", TOML)
    repo.write("src/app/gone.py", "-- a\n+++ b\n\nc = 1\n")
    repo.write("src/app/a.py", "x = 1\n")
    base = repo.commit()
    _ = repo.git("rm", "-q", "src/app/gone.py")
    repo.write("src/app/a.py", "--- x\n")
    head = repo.commit()
    stats = changed_lines(repo.root, base, head)
    assert stats == [("src/app/a.py", 1, 1), ("src/app/gone.py", 0, 3)]
    total, _ = net_lines(config_at(repo.root, head), stats, {"app"})
    assert total == -3
