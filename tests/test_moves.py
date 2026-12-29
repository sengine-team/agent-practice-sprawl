"""Moved files keep their baseline findings (owner decision 50)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import BASELINE_PATH, Baseline, Entry, load_baseline
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.ratchet.carry import follow_moves
from agent_practice_sprawl.ratchet.commits import baseline_commit
from agent_practice_sprawl.ratchet.moved_edges import (
    edge_importers,
    edge_origins,
    imports_at,
)
from agent_practice_sprawl.ratchet.moves import OUT_OF_TIME, Moves, moves_since_baseline
from agent_practice_sprawl.ratchet.renames import SKIPPED_DETAIL, renamed_since
from agent_practice_sprawl.readers import gitcalls
from agent_practice_sprawl.readers.gitcalls import Deadline
from agent_practice_sprawl.readers.graph import EDGE_IMPORTERS
from agent_practice_sprawl.records import Measurement

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping

type GitRepo = Callable[[dict[str, str]], Path]

FAKE_TOOL = Path(__file__).parent / "fixtures" / "fake_tool.py"
BODY = "".join(f"line_{n} = {n}\n" for n in range(20))
PKG = "src/app"
USER = f"{PKG}/old/user.py"
MOVED = f"{PKG}/new/user.py"
SPLIT = f"{PKG}/split/user.py"
"""In module ``split``, which did not exist at the baseline's commit."""
UTIL = f"{PKG}/lib/util.py"
EXTRA = f"{PKG}/lib/extra.py"
STAYS = f"{PKG}/old/stays.py"
MODULE = """
[[module]]
name = "{0}"
paths = ["{1}/{0}/**"]
budget_lines = 500
reason = "test"
owns = "test code"
"""
AGENT_PRACTICE_SPRAWL_TOML = '[growth]\nmode = "enforce"\n' + "".join(
    MODULE.format(name, PKG) for name in ("lib", "old", "new")
)
CFG = parse_config(AGENT_PRACTICE_SPRAWL_TOML)
FILES = {
    "agent-practice-sprawl.toml": AGENT_PRACTICE_SPRAWL_TOML,
    "AGENTS.md": "# a\n",
    f"{PKG}/__init__.py": "",
    f"{PKG}/lib/__init__.py": "",
    UTIL: "VALUE = 1\n",
    EXTRA: "OTHER = 2\n",
    f"{PKG}/old/__init__.py": "",
    USER: "from app.lib import util\n" + BODY,
    f"{PKG}/new/__init__.py": "",
    f"{PKG}/new/keep.py": "KEEP = 1\n",
}


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    )
    return done.stdout


def head(root: Path) -> str:
    return git(root, "rev-parse", "HEAD").strip()


def follow(
    b: Baseline,
    m: Measurement,
    renames: dict[str, str],
    imported: Mapping[str, Collection[str]],
) -> Baseline:
    """Follow ``renames``, where ``imported`` maps each old file to the old
    paths it imported at the baseline's commit."""
    traced = edge_origins(Moves(renames, CFG), edge_importers(m.extra), imported)
    return follow_moves(b, m, renames, traced=traced)


def measured(
    edges: Mapping[str, list[str]], clones: Mapping[str, int] | None = None
) -> Measurement:
    return Measurement(
        module_lines={},
        counts={"edges": dict.fromkeys(edges, 1), "clones": dict(clones or {})},
        extra={EDGE_IMPORTERS: dict(edges)},
        large_files={},
        unavailable={},
        sections_by_source={"graph": ["edges"], "jscpd": ["clones"]},
    )


def baseline(edges: list[str], clones: Mapping[str, int] | None = None) -> Baseline:
    return Baseline(
        sections={
            "edges": {ident: Entry(1) for ident in edges},
            "clones": {ident: Entry(v) for ident, v in (clones or {}).items()},
        }
    )


# The rename map --------------------------------------------------------------


def test_renamed_since_reads_committed_staged_and_untracked_moves(
    git_repo: GitRepo,
) -> None:
    glob = "*" if os.name == "posix" else "[1]"
    old_special = f"sp ace/é{glob}.py"
    new_special = f"sp ace/ü{glob}.py"
    root = git_repo({"a.py": BODY, "b.py": BODY + "b\n", old_special: BODY + "c\n"})
    base = head(root)
    git(root, "mv", "a.py", "committed.py")
    git(root, "commit", "-qm", "move a")
    git(root, "mv", "b.py", "staged.py")
    (root / old_special).rename(root / new_special)
    status = git(root, "status", "--porcelain")
    assert renamed_since(root, base).renames == {
        "a.py": "committed.py",
        "b.py": "staged.py",
        old_special: new_special,
    }
    assert git(root, "status", "--porcelain") == status


def test_renamed_since_counts_a_move_with_small_edits(git_repo: GitRepo) -> None:
    root = git_repo({"a.py": BODY})
    git(root, "mv", "a.py", "b.py")
    (root / "b.py").write_text(BODY + "one more line\n", encoding="utf-8")
    assert renamed_since(root, "HEAD").renames == {"a.py": "b.py"}


def test_renamed_since_gives_paths_relative_to_a_root_below_the_top(
    git_repo: GitRepo,
) -> None:
    top = git_repo({"sub/a.py": BODY, "other/x.py": BODY + "x\n"})
    git(top, "mv", "sub/a.py", "sub/b.py")
    git(top, "mv", "other/x.py", "other/y.py")
    assert renamed_since(top / "sub", "HEAD").renames == {"a.py": "b.py"}


def test_renamed_since_says_when_git_skipped_rename_detection(
    git_repo: GitRepo,
) -> None:
    root = git_repo({"a.py": BODY, "b.py": BODY + "b\n"})
    git(root, "config", "diff.renameLimit", "1")
    for old, new in (("a.py", "c.py"), ("b.py", "d.py")):
        git(root, "mv", old, new)
        (root / new).write_text(BODY + new + "\n", encoding="utf-8")
    renamed = renamed_since(root, "HEAD")
    assert renamed.skipped
    assert moves_since_baseline(root, CFG).skipped


def test_renamed_since_without_head_or_repo_is_empty(tmp_path: Path) -> None:
    assert renamed_since(tmp_path, "HEAD").renames == {}
    git(tmp_path, "init", "-q")
    assert renamed_since(tmp_path, "HEAD").renames == {}


def test_baseline_commit_is_the_last_commit_that_changed_the_baseline(
    git_repo: GitRepo,
) -> None:
    root = git_repo({"a.py": BODY})
    assert baseline_commit(root) is None
    (root / ".agent-practice-sprawl").mkdir()
    (root / ".agent-practice-sprawl" / "baseline.json").write_text(
        "{}\n", encoding="utf-8"
    )
    assert baseline_commit(root) is None
    git(root, "add", "-A")
    git(root, "commit", "-qm", "baseline")
    saved = head(root)
    git(root, "commit", "-q", "--allow-empty", "-m", "later")
    assert baseline_commit(root) == saved


def test_a_renamed_baseline_keeps_the_commit_that_measured_it(
    git_repo: GitRepo,
) -> None:
    """Moving to the current names must not hide the moves made before it."""
    old_files = {k: v for k, v in FILES.items() if k != "agent-practice-sprawl.toml"}
    root = git_repo(
        {
            **old_files,
            "sprawl.toml": AGENT_PRACTICE_SPRAWL_TOML,
            ".sprawl/baseline.json": "{}\n",
        }
    )
    measured = head(root)
    git(root, "mv", USER, MOVED)
    git(root, "commit", "-qm", "move")
    git(root, "mv", "sprawl.toml", "agent-practice-sprawl.toml")
    git(root, "mv", ".sprawl", ".agent-practice-sprawl")
    git(root, "commit", "-qm", "rename to the current names")
    assert baseline_commit(root) == measured
    moves = moves_since_baseline(root, CFG)
    assert moves.commit == measured
    assert moves.renames[USER] == MOVED
    assert moves.old_module(MOVED) == "old"
    assert moves.notes == ()


BIG_BASELINE = "".join(f'{{"entry_{n}": {n}}}\n' for n in range(40))


def test_a_rename_that_also_edits_the_baseline_is_its_commit(
    git_repo: GitRepo,
) -> None:
    root = git_repo({**FILES, ".sprawl/baseline.json": BIG_BASELINE})
    git(root, "mv", ".sprawl", ".agent-practice-sprawl")
    (root / ".agent-practice-sprawl/baseline.json").write_text(
        BIG_BASELINE.replace("entry_3", "entry_three"), encoding="utf-8"
    )
    git(root, "commit", "-qam", "rename and edit one line")
    assert baseline_commit(root) == head(root)


def test_an_edit_after_a_pure_rename_is_the_baseline_commit(git_repo: GitRepo) -> None:
    root = git_repo({**FILES, ".sprawl/baseline.json": BIG_BASELINE})
    git(root, "mv", ".sprawl", ".agent-practice-sprawl")
    git(root, "commit", "-qm", "rename")
    (root / ".agent-practice-sprawl/baseline.json").write_text(
        BIG_BASELINE + "{}\n", encoding="utf-8"
    )
    git(root, "commit", "-qam", "check")
    assert baseline_commit(root) == head(root)


def test_moves_through_two_earlier_names_reach_the_measuring_commit(
    git_repo: GitRepo,
) -> None:
    root = git_repo({**FILES, ".growth/baseline.json": BIG_BASELINE})
    measured = head(root)
    git(root, "mv", ".growth", ".sprawl")
    git(root, "commit", "-qm", "to sprawl")
    git(root, "mv", ".sprawl", ".agent-practice-sprawl")
    git(root, "commit", "-qm", "to agent-practice-sprawl")
    assert baseline_commit(root) == measured


def test_a_renamed_baseline_is_followed_from_a_subfolder(git_repo: GitRepo) -> None:
    root = git_repo(
        {"tool/AGENTS.md": "# a\n", "tool/.sprawl/baseline.json": BIG_BASELINE}
    )
    measured = head(root)
    git(root / "tool", "mv", ".sprawl", ".agent-practice-sprawl")
    git(root, "commit", "-qm", "rename")
    assert baseline_commit(root / "tool") == measured


def test_an_identical_unrelated_file_is_not_taken_for_the_old_baseline(
    git_repo: GitRepo,
) -> None:
    root = git_repo({**FILES, "notes/copy.json": BIG_BASELINE})
    git(root, "rm", "-q", "notes/copy.json")
    (root / ".agent-practice-sprawl").mkdir()
    (root / ".agent-practice-sprawl/baseline.json").write_text(
        BIG_BASELINE, encoding="utf-8"
    )
    git(root, "add", "-A")
    git(root, "commit", "-qm", "first baseline")
    assert baseline_commit(root) == head(root)


def test_a_baseline_changed_since_its_commit_follows_moves_since_head(
    git_repo: GitRepo,
) -> None:
    root = git_repo({**FILES, ".agent-practice-sprawl/baseline.json": "{}\n"})
    git(root, "mv", USER, MOVED)
    git(root, "commit", "-qm", "move")
    (root / ".agent-practice-sprawl/baseline.json").write_text(
        "{ }\n", encoding="utf-8"
    )
    assert baseline_commit(root) is None
    assert moves_since_baseline(root, CFG) == Moves({}, CFG)


def test_moves_since_baseline_reads_the_config_of_the_baseline_commit(
    git_repo: GitRepo,
) -> None:
    root = git_repo({**FILES, ".agent-practice-sprawl/baseline.json": "{}\n"})
    toml = root / "agent-practice-sprawl.toml"
    toml.write_text(
        AGENT_PRACTICE_SPRAWL_TOML.replace('"old"', '"renamed"'), encoding="utf-8"
    )
    git(root, "mv", USER, MOVED)
    git(root, "commit", "-qam", "move and rename the module")
    moves = moves_since_baseline(root, CFG)
    assert moves.renames == {USER: MOVED}
    assert moves.old_path(MOVED) == USER
    assert moves.old_module(MOVED) == "old"
    assert moves.notes == ()


def test_a_missing_or_bad_old_config_falls_back_to_the_current_one_with_a_note(
    git_repo: GitRepo,
) -> None:
    root = git_repo({".agent-practice-sprawl/baseline.json": "{}\n", USER: BODY})
    (root / "agent-practice-sprawl.toml").write_text(
        AGENT_PRACTICE_SPRAWL_TOML, encoding="utf-8"
    )
    missing = moves_since_baseline(root, CFG)
    assert missing.before == CFG
    assert missing.notes == (
        f"no agent-practice-sprawl.toml at the baseline's commit {head(root)[:12]}; moved files "
        "take their old modules from the current agent-practice-sprawl.toml",
    )
    (root / "agent-practice-sprawl.toml").write_text("[[[ not toml\n", encoding="utf-8")
    (root / ".agent-practice-sprawl/baseline.json").write_text(
        "{ }\n", encoding="utf-8"
    )
    git(root, "add", "-A")
    git(root, "commit", "-qm", "bad config")
    bad = moves_since_baseline(root, CFG)
    assert bad.before == CFG
    assert len(bad.notes) == 1
    assert bad.notes[0].startswith("agent-practice-sprawl.toml is not valid TOML")


def test_out_of_time_follows_no_moves_and_says_so(git_repo: GitRepo) -> None:
    root = git_repo({**FILES, ".agent-practice-sprawl/baseline.json": "{}\n"})
    git(root, "mv", USER, MOVED)
    assert moves_since_baseline(root, CFG, deadline=Deadline(0)) == Moves(
        {}, CFG, notes=(OUT_OF_TIME,)
    )
    ticks = iter([0.0, 0.0, 0.0, 99.0])
    late = Deadline(10, clock=lambda: next(ticks, 99.0))
    assert moves_since_baseline(root, CFG, deadline=late).notes == (OUT_OF_TIME,)


def test_imports_at_reads_absolute_and_relative_imports_at_a_commit(
    git_repo: GitRepo,
) -> None:
    text = "from ..lib import util\nfrom app.lib.extra import OTHER\nimport os\n"
    root = git_repo({**FILES, USER: text})
    base = head(root)
    (root / USER).write_text("VALUE = 3\n", encoding="utf-8")
    found = imports_at(root, base, [USER, "missing.py"], Deadline())
    assert found == {USER: frozenset({UTIL, EXTRA, f"{PKG}/lib/__init__.py"})}


def test_moves_since_baseline_without_a_committed_baseline_uses_head(
    git_repo: GitRepo,
) -> None:
    root = git_repo(FILES)
    git(root, "mv", USER, MOVED)
    git(root, "commit", "-qm", "move")
    assert moves_since_baseline(root, CFG) == Moves({}, CFG)


# Following moves in the baseline ---------------------------------------------


def test_an_importer_moved_into_a_new_module_keeps_its_edge() -> None:
    b = baseline([f"old -> lib : {UTIL}"])
    m = measured({f"split -> lib : {UTIL}": [SPLIT]})
    moved = follow(b, m, {USER: SPLIT}, {USER: {UTIL}})
    assert compare(m, moved, CFG) == []


def test_an_imported_file_moved_into_a_new_module_keeps_its_edge() -> None:
    target = f"{PKG}/split/util.py"
    b = baseline([f"old -> lib : {UTIL}"])
    m = measured({f"old -> split : {target}": [USER]})
    moved = follow(b, m, {UTIL: target}, {USER: {UTIL}})
    assert compare(m, moved, CFG) == []


@pytest.mark.parametrize(
    ("renames", "edge"),
    [
        ({USER: MOVED}, f"new -> lib : {UTIL}"),
        ({UTIL: f"{PKG}/new/util.py"}, f"old -> new : {PKG}/new/util.py"),
        ({UTIL: f"{PKG}/lib/helpers.py"}, f"new -> lib : {PKG}/lib/helpers.py"),
    ],
    ids=["importer moved", "imported moved", "config-only with a moved target"],
)
def test_an_end_that_joins_an_existing_module_makes_its_edge_new(
    renames: dict[str, str], edge: str
) -> None:
    # The consumer rule's twin (owner decision 50): joining a module that
    # existed at the baseline's commit, by a move or by agent-practice-sprawl.toml alone,
    # is a new import for that module.
    b = baseline([f"old -> lib : {UTIL}"])
    m = measured({edge: [renames.get(USER, USER)]})
    moved = follow(b, m, renames, {USER: {UTIL}})
    assert [f.identity for f in compare(m, moved, CFG)] == [edge]


def test_a_new_import_in_a_moved_file_is_still_new() -> None:
    b = baseline([f"old -> lib : {UTIL}"])
    m = measured(
        {f"split -> lib : {UTIL}": [SPLIT], f"split -> lib : {EXTRA}": [SPLIT]}
    )
    moved = follow(b, m, {USER: SPLIT}, {USER: {UTIL}})
    assert [(f.kind, f.identity) for f in compare(m, moved, CFG)] == [
        ("edges", f"split -> lib : {EXTRA}")
    ]


def test_an_edge_split_across_two_modules_keeps_both_parts() -> None:
    b = baseline([f"old -> lib : {UTIL}"])
    m = measured({f"old -> lib : {UTIL}": [STAYS], f"split -> lib : {UTIL}": [SPLIT]})
    moved = follow(b, m, {USER: SPLIT}, {USER: {UTIL}, STAYS: {UTIL}})
    assert compare(m, moved, CFG) == []


def test_a_moved_file_importing_what_only_another_old_file_imported_is_new() -> None:
    b = baseline([f"old -> lib : {UTIL}"])
    m = measured({f"old -> lib : {UTIL}": [STAYS], f"split -> lib : {UTIL}": [SPLIT]})
    moved = follow(b, m, {USER: SPLIT}, {USER: set(), STAYS: {UTIL}})
    assert [f.identity for f in compare(m, moved, CFG)] == [f"split -> lib : {UTIL}"]


def test_a_file_split_into_a_new_module_by_config_alone_keeps_its_edge() -> None:
    b = baseline([f"old -> lib : {UTIL}"])
    m = measured({f"split -> lib : {UTIL}": [USER]})
    assert compare(m, follow(b, m, {}, {USER: {UTIL}}), CFG) == []


def test_an_imported_file_split_into_a_new_module_by_config_keeps_its_edge() -> None:
    b = baseline([f"old -> lib : {UTIL}"])
    m = measured({f"old -> split : {UTIL}": [USER]})
    assert compare(m, follow(b, m, {}, {USER: {UTIL}}), CFG) == []


def test_an_import_inside_a_module_split_by_config_in_two_is_new() -> None:
    b = baseline([f"old -> lib : {UTIL}"])
    m = measured({f"split_a -> split_b : {STAYS}": [USER]})
    moved = follow(b, m, {}, {USER: {STAYS}})
    found = [f.identity for f in compare(m, moved, CFG)]
    assert found == [f"split_a -> split_b : {STAYS}"]


def test_a_config_split_file_that_did_not_import_the_path_then_is_new() -> None:
    b = baseline([f"old -> lib : {UTIL}"])
    m = measured({f"split -> lib : {UTIL}": [USER]})
    moved = follow(b, m, {}, {USER: set()})
    assert [f.identity for f in compare(m, moved, CFG)] == [f"split -> lib : {UTIL}"]


def test_a_config_change_into_an_existing_module_is_still_new() -> None:
    b = baseline([f"old -> lib : {UTIL}"])
    m = measured({f"new -> lib : {UTIL}": [USER]})
    moved = follow(b, m, {}, {USER: {UTIL}})
    assert [f.identity for f in compare(m, moved, CFG)] == [f"new -> lib : {UTIL}"]


def test_a_moved_self_copy_is_not_new_but_a_bigger_one_is_worse() -> None:
    b = baseline([], {f"{USER} <> {USER}": 9})
    same = measured({}, {f"{MOVED} <> {MOVED}": 9})
    assert compare(same, follow_moves(b, same, {USER: MOVED}), CFG) == []
    bigger = measured({}, {f"{MOVED} <> {MOVED}": 12})
    findings = compare(bigger, follow_moves(b, bigger, {USER: MOVED}), CFG)
    assert [(f.kind, f.detail) for f in findings] == [
        ("clones", "12 copied lines (baseline 9)")
    ]


# End to end: check after a move ----------------------------------------------


def _tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    grimp = tmp_path / "grimp.py"
    grimp.write_text(
        "import sys\n"
        f"sys.stdout.write(open({str(tmp_path / 'grimp.json')!r}).read())\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_GRIMP", f"{sys.executable} {grimp}")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", "true")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", f"{sys.executable} {FAKE_TOOL}")
    monkeypatch.setenv("FAKE_TOOL_REPORT", str(tmp_path / "jscpd.json"))
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", "true")


def _measures(
    tmp_path: Path, user: str, imports: list[str], *others: tuple[str, str]
) -> None:
    """Make the fake grimp and jscpd see ``user`` import ``imports`` and copy
    itself, and each of ``others`` as one more import edge."""
    pairs = [*([user, imported] for imported in imports), *map(list, others)]
    edges = {"edges": pairs}
    (tmp_path / "grimp.json").write_text(json.dumps(edges), encoding="utf-8")
    copy = {"name": user, "start": 2, "end": 10}
    report = {"duplicates": [{"firstFile": copy, "secondFile": copy, "lines": 9}]}
    (tmp_path / "jscpd.json").write_text(json.dumps(report), encoding="utf-8")


def _failures(
    root: Path, capsys: pytest.CaptureFixture[str], kind: str = "FAIL"
) -> list[str]:
    main(["check", "--root", str(root), "--no-update"])
    lines = capsys.readouterr().out.splitlines()
    return [line for line in lines if line.startswith(kind)]


def _seeded(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    files: Mapping[str, str] = FILES,
) -> Path:
    """A repo whose first check wrote a baseline holding USER's edge and copy."""
    root = git_repo(dict(files))
    _tools(tmp_path, monkeypatch)
    _measures(tmp_path, USER, [UTIL])
    main(["check", "--update", "--root", str(root)])
    capsys.readouterr()
    return root


def _committed(root: Path) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-qm", "baseline")


SPLIT_TOML = AGENT_PRACTICE_SPRAWL_TOML + MODULE.format("split", PKG)
SPLIT_CLONE = f"{SPLIT} <> {SPLIT}"
ACCEPT_REASON = "Keep this fixture for regression coverage"


def _commit_split(
    root: Path, old: str = USER, new: str = SPLIT, config: str = SPLIT_TOML
) -> None:
    (root / "agent-practice-sprawl.toml").write_text(config, encoding="utf-8")
    (root / new).parent.mkdir()
    (root / new).parent.joinpath("__init__.py").write_text("", encoding="utf-8")
    git(root, "mv", old, new)
    git(root, "add", "-A")
    git(root, "commit", "-qm", "split user into its own module")


def _accept_split_clone(root: Path) -> None:
    assert (
        main(
            [
                "accept",
                "--root",
                str(root),
                "clones",
                SPLIT_CLONE,
                "--reason",
                ACCEPT_REASON,
            ]
        )
        == 0
    )


@pytest.mark.parametrize("committed", [False, True], ids=["staged", "committed"])
def test_partial_accept_keeps_the_origin_of_older_identities(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    committed: bool,
) -> None:
    root = _seeded(git_repo, tmp_path, monkeypatch, capsys)
    _committed(root)
    origin = head(root)
    _commit_split(root)
    _measures(tmp_path, SPLIT, [UTIL])
    _accept_split_clone(root)
    capsys.readouterr()
    git(root, "add", "--", str(BASELINE_PATH))
    if committed:
        git(root, "commit", "-qm", "accept clone")
        assert _failures(root, capsys) == []
    else:
        fails = _failures(root, capsys)
        assert [f for f in fails if not f.startswith("FAIL limit-weakening ")] == []
    assert load_baseline(root).identity_origin == origin


@pytest.mark.parametrize("dirty_rewrite", [False, True], ids=["at-head", "dirty"])
def test_update_rebases_normalized_identities_after_partial_accept(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    dirty_rewrite: bool,
) -> None:
    root = _seeded(git_repo, tmp_path, monkeypatch, capsys)
    _committed(root)
    _commit_split(root)
    replacement = head(root)
    _measures(tmp_path, SPLIT, [UTIL])
    _accept_split_clone(root)
    if dirty_rewrite:
        (root / SPLIT).write_text(FILES[USER] + "\nVALUE = 1\n", encoding="utf-8")
    assert main(["update", "--root", str(root)]) == 0
    capsys.readouterr()
    saved = load_baseline(root)
    assert set(saved.sections["edges"]) == {f"split -> lib : {UTIL}"}
    assert saved.identity_origin == (None if dirty_rewrite else replacement)
    assert saved.sections["clones"][SPLIT_CLONE].reason == ACCEPT_REASON
    _committed(root)

    next_split = f"{PKG}/next_split/user.py"
    _commit_split(
        root, SPLIT, next_split, SPLIT_TOML + MODULE.format("next_split", PKG)
    )
    _measures(tmp_path, next_split, [UTIL])
    assert _failures(root, capsys) == []


def test_check_after_a_committed_move_reports_no_moved_edge_or_copy(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _seeded(git_repo, tmp_path, monkeypatch, capsys)
    _committed(root)
    _commit_split(root)
    _measures(tmp_path, SPLIT, [UTIL])
    assert _failures(root, capsys) == []

    _measures(tmp_path, SPLIT, [UTIL, EXTRA])
    assert _failures(root, capsys) == [
        f"FAIL edges split -> lib : {EXTRA}: new import across modules"
    ]


def test_check_after_a_move_into_an_existing_module_reports_the_edge(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _seeded(git_repo, tmp_path, monkeypatch, capsys)
    _committed(root)
    git(root, "mv", USER, MOVED)
    git(root, "commit", "-qm", "move user into new")
    _measures(tmp_path, MOVED, [UTIL])
    assert _failures(root, capsys) == [
        f"FAIL edges new -> lib : {UTIL}: new import across modules"
    ]


def test_check_without_a_committed_baseline_does_not_follow_a_committed_move(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _seeded(git_repo, tmp_path, monkeypatch, capsys)
    git(root, "mv", USER, MOVED)
    git(root, "commit", "-qm", "move user into new")
    _measures(tmp_path, MOVED, [UTIL])
    assert _failures(root, capsys) == [
        f"FAIL clones {MOVED} <> {MOVED}: 9 copied lines (baseline none)",
        f"FAIL edges new -> lib : {UTIL}: new import across modules",
    ]


def test_check_reports_a_moved_file_importing_what_another_old_file_imported(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    files = {**FILES, USER: BODY, STAYS: "from app.lib import util\n"}
    root = git_repo(files)
    _tools(tmp_path, monkeypatch)
    _measures(tmp_path, USER, [], (STAYS, UTIL))
    main(["check", "--update", "--root", str(root)])
    _committed(root)
    git(root, "mv", USER, MOVED)
    (root / MOVED).write_text("from app.lib import util\n" + BODY, encoding="utf-8")
    _measures(tmp_path, MOVED, [UTIL], (STAYS, UTIL))
    assert _failures(root, capsys) == [
        f"FAIL edges new -> lib : {UTIL}: new import across modules"
    ]


def test_check_out_of_time_notes_that_moves_were_not_followed(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _seeded(git_repo, tmp_path, monkeypatch, capsys)
    _committed(root)
    git(root, "mv", USER, MOVED)
    _measures(tmp_path, MOVED, [UTIL])
    monkeypatch.setattr(gitcalls, "GIT_SECONDS", 0.0)
    assert f"INFO {OUT_OF_TIME}" in _failures(root, capsys, "INFO")


def test_check_warns_when_git_skipped_rename_detection(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _seeded(git_repo, tmp_path, monkeypatch, capsys)
    _committed(root)
    git(root, "config", "diff.renameLimit", "1")
    for old, new in ((UTIL, f"{PKG}/lib/helpers.py"), (EXTRA, f"{PKG}/lib/more.py")):
        git(root, "mv", old, new)
        (root / new).write_text(f"# {new}\n{BODY}", encoding="utf-8")
    warns = _failures(root, capsys, "WARN moves")
    assert warns == [f"WARN moves renames: {SKIPPED_DETAIL}"]
