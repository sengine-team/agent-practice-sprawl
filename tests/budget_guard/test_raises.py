"""Reading a module's budget raises from git history."""

from __future__ import annotations

import shutil
from datetime import date
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.budget_guard.raises import (
    History,
    Raise,
    due_modules,
    read_raises,
)
from agent_practice_sprawl.readers.gitcalls import Deadline
from gitrepo import budgets, commit, config, git, init

if TYPE_CHECKING:
    from pathlib import Path

TODAY = date(2026, 6, 1)


def raise_of(module: str, old: int, new: int, day: str) -> Raise:
    return Raise(module, old, new, date.fromisoformat(day))


@pytest.mark.parametrize(
    ("second", "third"),
    [
        (config(a=8, b=5, c=99), config(a=8, b=5, c=99) + "# x\n"),
        ("not [toml", config(a=50)),
    ],
    ids=["lowered-or-new", "broken"],
)
def test_lowering_new_module_and_broken_config_are_not_raises(
    tmp_path: Path, second: str, third: str
) -> None:
    root = init(tmp_path / "r")
    commit(root, {"agent-practice-sprawl.toml": config(a=10, b=5)}, "2026-01-01")
    commit(root, {"agent-practice-sprawl.toml": second}, "2026-01-02")
    commit(root, {"agent-practice-sprawl.toml": third}, "2026-01-03")
    assert read_raises(root, TODAY).raises == ()


def test_uncommitted_raise_counts_today(tmp_path: Path) -> None:
    root = init(tmp_path / "r")
    commit(root, {"agent-practice-sprawl.toml": config(a=10)}, "2026-01-01")
    (root / "agent-practice-sprawl.toml").write_text(config(a=30), encoding="utf-8")
    assert read_raises(root, TODAY).raises == (raise_of("a", 10, 30, "2026-06-01"),)


def test_same_raise_on_two_branches_counts_once(tmp_path: Path) -> None:
    root = init(tmp_path / "r")
    commit(
        root, {"agent-practice-sprawl.toml": config(a=10), "x.txt": "0"}, "2026-01-01"
    )
    git(root, "checkout", "-q", "-b", "other")
    commit(root, {"agent-practice-sprawl.toml": config(a=20)}, "2026-01-09")
    git(root, "checkout", "-q", "main")
    commit(
        root, {"agent-practice-sprawl.toml": config(a=20), "y.txt": "1"}, "2026-01-03"
    )
    git(root, "merge", "-q", "--no-edit", "-X", "ours", "other", day="2026-01-10")
    assert read_raises(root, TODAY).raises == (raise_of("a", 10, 20, "2026-01-03"),)


@pytest.mark.parametrize(
    "previous", ["agentic-sprawl.toml", "sprawl.toml", "growth.toml"]
)
def test_former_config_name_history_counts(tmp_path: Path, previous: str) -> None:
    root = init(tmp_path / "r")
    commit(root, {previous: config(a=10)}, "2026-01-01")
    commit(root, {previous: config(a=20)}, "2026-01-02")
    git(root, "mv", previous, "agent-practice-sprawl.toml")
    commit(root, {"agent-practice-sprawl.toml": config(a=40)}, "2026-01-03")
    assert read_raises(root, TODAY).raises == (
        raise_of("a", 10, 20, "2026-01-02"),
        raise_of("a", 20, 40, "2026-01-03"),
    )


@pytest.mark.parametrize("folder", ["sub", "my dir"])
def test_root_below_repo_top(tmp_path: Path, folder: str) -> None:
    top = init(tmp_path / "r")
    commit(top, {f"{folder}/agent-practice-sprawl.toml": config(a=10)}, "2026-01-01")
    commit(top, {f"{folder}/agent-practice-sprawl.toml": config(a=20)}, "2026-01-02")
    found = read_raises(top / folder, TODAY)
    assert found == History((raise_of("a", 10, 20, "2026-01-02"),), None)


@pytest.mark.parametrize("commits", [0, 1])
def test_too_little_history_gives_nothing(tmp_path: Path, commits: int) -> None:
    root = init(tmp_path / "r")
    (root / "agent-practice-sprawl.toml").write_text(config(a=10), encoding="utf-8")
    if commits:
        commit(root, {}, "2026-01-01")
    assert read_raises(root, TODAY) == History((), None)


def test_shallow_clone_skips_and_notes(tmp_path: Path) -> None:
    origin = init(tmp_path / "origin")
    budgets(origin, (10, "2026-01-01"), (20, "2026-01-02"))
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "--depth", "1", f"file://{origin}", str(clone))
    history = read_raises(clone, TODAY)
    assert history.raises == ()
    assert "shallow" in (history.note or "")


def test_spent_deadline_or_missing_git_notes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = init(tmp_path / "r")
    commit(root, {"agent-practice-sprawl.toml": config(a=10)}, "2026-01-01")
    spent = read_raises(root, TODAY, Deadline(0.0))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    assert shutil.which("git") is None
    for history in (spent, read_raises(root, TODAY)):
        assert (history.raises, bool(history.note)) == ((), True)


@pytest.mark.parametrize(
    ("days", "pair"),
    [
        (["2026-01-01", "2026-01-31", "2026-03-15"], (0, 1)),
        (["2026-01-01", "2026-01-10", "2026-05-01", "2026-05-02"], (2, 3)),
    ],
)
def test_due_takes_the_latest_pair_within_30_days(
    days: list[str], pair: tuple[int, int]
) -> None:
    raises = [raise_of("a", n, n + 1, day) for n, day in enumerate(days)]
    assert due_modules(raises) == {"a": (raises[pair[0]], raises[pair[1]])}


def test_raises_are_dated_by_author_not_committer(tmp_path: Path) -> None:
    root = init(tmp_path / "r")
    stamp = "2026-05-30"
    commit(
        root,
        {"agent-practice-sprawl.toml": config(a=10)},
        "2026-01-01",
        committed=stamp,
    )
    commit(
        root,
        {"agent-practice-sprawl.toml": config(a=20)},
        "2026-01-05",
        committed=stamp,
    )
    commit(
        root,
        {"agent-practice-sprawl.toml": config(a=30)},
        "2026-03-10",
        committed=stamp,
    )
    days = [r.day for r in read_raises(root, TODAY).raises]
    assert days == [date(2026, 1, 5), date(2026, 3, 10)]


def test_directory_at_config_path_does_not_skew_later_blobs(tmp_path: Path) -> None:
    root = init(tmp_path / "r")
    budgets(root, (10, "2026-01-01"), (20, "2026-01-02"))
    git(root, "rm", "-q", "agent-practice-sprawl.toml")
    commit(root, {"agent-practice-sprawl.toml/inner.txt": "x" * 50}, "2026-01-03")
    git(root, "rm", "-q", "-r", "agent-practice-sprawl.toml")
    commit(
        root, {"agent-practice-sprawl.toml": config(a=5), "z.txt": "z"}, "2026-01-04"
    )
    assert read_raises(root, TODAY).raises == (raise_of("a", 10, 20, "2026-01-02"),)


SPLITS = [
    pytest.param({"core": 400, "a": 300, "b": 400}, [], id="transfer"),
    pytest.param(
        {"core": 400, "a": 300, "b": 600},
        [("a", 100, 300), ("b", 100, 600)],
        id="more-than-removed",
    ),
    pytest.param({"a": 600, "b": 100}, [], id="module-removed"),
]
START = {"core": 1000, "a": 100, "b": 100}


def split_repo(root: Path, after: dict[str, int], *, uncommitted: bool = False) -> None:
    start = START if "core" in after else {**START, "core": 900}
    commit(root, {"agent-practice-sprawl.toml": config(**start)}, "2026-01-01")
    if uncommitted:
        (root / "agent-practice-sprawl.toml").write_text(
            config(**after), encoding="utf-8"
        )
    else:
        commit(root, {"agent-practice-sprawl.toml": config(**after)}, "2026-01-02")


@pytest.mark.parametrize("uncommitted", [False, True])
@pytest.mark.parametrize(("after", "counted"), SPLITS)
def test_transfer_in_a_split_is_not_a_raise(
    tmp_path: Path,
    after: dict[str, int],
    counted: list[tuple[str, int, int]],
    uncommitted: bool,
) -> None:
    root = init(tmp_path / "r")
    split_repo(root, after, uncommitted=uncommitted)
    found = [(r.module, r.old, r.new) for r in read_raises(root, TODAY).raises]
    assert found == counted


def test_split_then_one_real_raise_is_not_due(tmp_path: Path) -> None:
    root = init(tmp_path / "r")
    split_repo(root, {"core": 400, "a": 300, "b": 400})
    commit(
        root,
        {"agent-practice-sprawl.toml": config(core=400, a=350, b=400)},
        "2026-01-10",
    )
    assert due_modules(read_raises(root, TODAY).raises) == {}


def test_modules_are_grouped_separately() -> None:
    a = [raise_of("a", 1, 2, "2026-01-01"), raise_of("a", 2, 3, "2026-01-31")]
    b = [raise_of("b", 1, 2, "2026-01-01"), raise_of("b", 2, 3, "2026-02-01")]
    assert due_modules([a[0], b[0], a[1], b[1]]) == {"a": (a[0], a[1])}


def test_a_rename_does_not_excuse_a_raise(tmp_path: Path) -> None:
    root = init(tmp_path / "r")
    commit(root, {"agent-practice-sprawl.toml": config(x=500, a=100)}, "2026-01-01")
    commit(root, {"agent-practice-sprawl.toml": config(y=500, a=400)}, "2026-01-02")
    assert read_raises(root, TODAY).raises == (raise_of("a", 100, 400, "2026-01-02"),)


@pytest.mark.parametrize("uncommitted", [False, True])
@pytest.mark.parametrize(
    ("limits", "due"),
    [
        ([10, 20, 30, 0, 30], False),
        ([10, 20, 30, 0, 30, 31, 32], True),
        ([100, 150, 100, 120], False),
        ([100, 150, 120, 140], True),
        ([100, 150, 200, 150], False),
    ],
)
def test_raises_before_a_re_add_or_undone_later_do_not_count(
    tmp_path: Path, limits: list[int], due: bool, uncommitted: bool
) -> None:
    root = init(tmp_path / "r")
    for n, t in enumerate(limits, start=1):
        text = config(x=1, t=t) if t else config(x=1)
        if uncommitted and n == len(limits):
            (root / "agent-practice-sprawl.toml").write_text(text, encoding="utf-8")
        else:
            commit(root, {"agent-practice-sprawl.toml": text}, "2026-05-30")
    assert ("t" in due_modules(read_raises(root, TODAY).raises)) is due


def test_re_add_on_a_branch_counts_after_a_later_dated_parent(tmp_path: Path) -> None:
    root = init(tmp_path / "r")
    days = ["2026-01-02", "2026-01-09", "2026-01-10", "2026-05-01"]
    for t, stamp in zip([10, 20, 30, 0], days, strict=True):
        tables = {"x": 1, "t": t} if t else {"x": 1}
        commit(
            root,
            {"agent-practice-sprawl.toml": config(**tables)},
            "2026-01-02",
            committed=stamp,
        )
    git(root, "checkout", "-q", "-b", "side")
    commit(root, {"agent-practice-sprawl.toml": config(x=1, t=30)}, "2026-01-05")
    git(root, "checkout", "-q", "main")
    commit(root, {"agent-practice-sprawl.toml": config(x=2)}, "2026-01-06")
    git(root, "merge", "-q", "--no-edit", "-X", "ours", "side", day="2026-01-07")
    assert due_modules(read_raises(root, TODAY).raises) == {}
