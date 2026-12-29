"""A renamed importer is not a new consumer (owner decision 50, problem 5)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from agent_practice_sprawl.baseline import Baseline, Entry
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.ratchet import moved_consumers
from agent_practice_sprawl.ratchet.moved_consumers import (
    consumer_origins,
    renamed_importers,
    with_consumers,
)
from agent_practice_sprawl.ratchet.moves import OUT_OF_TIME, Moves
from agent_practice_sprawl.readers.graph import edge_id
from agent_practice_sprawl.scope.measurement import CONSUMER_SECTION

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    import pytest
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.gitcalls import Deadline

type GitRepo = Callable[[dict[str, str]], Path]

FAKE_TOOL = Path(__file__).parent / "fixtures" / "fake_tool.py"
PKG = "src/app"
USER = f"{PKG}/old/user.py"
MOVED = f"{PKG}/new/user.py"
UTIL = f"{PKG}/lib/util.py"
EXTRA = f"{PKG}/lib/extra.py"
THING = f"{PKG}/other/thing.py"
MODULE = """
[[module]]
name = "{0}"
paths = ["{1}"]
budget_lines = 500
reason = "test"
owns = "test code"
consumers = [{2}]
"""


def toml(*modules: tuple[str, str, str]) -> str:
    """agent-practice-sprawl.toml text for ``(name, path glob, listed consumer or "")`` modules."""
    body = "".join(
        MODULE.format(name, glob, f'"{user}"' if user else "")
        for name, glob, user in modules
    )
    return '[growth]\nmode = "enforce"\n' + body


LIB = ("lib", f"{PKG}/lib/**", "")
OLD = ("old", f"{PKG}/old/**", "")
OTHER = ("other", f"{PKG}/other/**", "")
SPLIT = ("split", USER, "")
BEFORE = parse_config(toml(LIB, OLD, OTHER))
LISTED = parse_config(toml(("lib", f"{PKG}/lib/**", "old"), OLD, OTHER))
AFTER = parse_config(toml(LIB, SPLIT, OLD, OTHER))
SPLIT_EDGE = {edge_id("split", "lib", UTIL): [USER]}
OLD_IMPORTS: dict[str, frozenset[str]] = {USER: frozenset({UTIL})}


def renamed_consumers(
    moves: Moves,
    cfg: Config,
    b: Baseline,
    importers: Mapping[str, list[str]],
    imported: Mapping[str, frozenset[str]],
) -> set[str]:
    """The consumer ids ``with_consumers`` adds to ``b``."""
    origins = consumer_origins(
        moves, renamed_importers(moves, cfg, importers), imported
    )
    after = with_consumers(b, origins, moves.before).sections[CONSUMER_SECTION]
    return set(after) - set(b.sections[CONSUMER_SECTION])


EMPTY = Baseline(sections={CONSUMER_SECTION: {}})
KNOWN = Baseline(sections={CONSUMER_SECTION: {"lib::old": Entry(1)}})


def test_an_importer_split_into_a_new_module_is_not_a_new_consumer() -> None:
    found = renamed_consumers(Moves({}, BEFORE), AFTER, KNOWN, SPLIT_EDGE, OLD_IMPORTS)
    assert found == {"lib::split"}


def test_an_old_consumer_the_old_charter_listed_counts_as_known() -> None:
    found = renamed_consumers(Moves({}, LISTED), AFTER, EMPTY, SPLIT_EDGE, OLD_IMPORTS)
    assert found == {"lib::split"}


def test_an_importer_moved_to_another_module_is_not_a_new_consumer() -> None:
    cfg = parse_config(toml(LIB, OLD, ("new", f"{PKG}/new/**", ""), OTHER))
    moves = Moves({USER: MOVED}, BEFORE)
    importers = {edge_id("new", "lib", UTIL): [MOVED]}
    found = renamed_consumers(moves, cfg, KNOWN, importers, OLD_IMPORTS)
    assert found == {"lib::new"}


def test_an_importer_moved_into_an_existing_module_is_a_new_consumer() -> None:
    moved = f"{PKG}/other/user.py"
    importers = {edge_id("other", "lib", UTIL): [moved]}
    found = renamed_consumers(
        Moves({USER: moved}, BEFORE), BEFORE, KNOWN, importers, OLD_IMPORTS
    )
    assert found == set()


def test_a_config_change_into_an_existing_module_is_a_new_consumer() -> None:
    cfg = parse_config(toml(LIB, ("other", USER, ""), OLD))
    importers = {edge_id("other", "lib", UTIL): [USER]}
    found = renamed_consumers(Moves({}, BEFORE), cfg, KNOWN, importers, OLD_IMPORTS)
    assert found == set()


def test_an_old_import_of_another_file_of_the_module_is_enough() -> None:
    imported = {USER: frozenset({EXTRA})}
    found = renamed_consumers(Moves({}, BEFORE), AFTER, KNOWN, SPLIT_EDGE, imported)
    assert found == {"lib::split"}


def test_a_renamed_importer_that_never_imported_the_module_is_a_new_consumer() -> None:
    imported = {USER: frozenset({THING})}
    found = renamed_consumers(Moves({}, BEFORE), AFTER, KNOWN, SPLIT_EDGE, imported)
    assert found == set()


def test_a_consumer_unknown_at_the_baseline_stays_new() -> None:
    found = renamed_consumers(Moves({}, BEFORE), AFTER, EMPTY, SPLIT_EDGE, OLD_IMPORTS)
    assert found == set()


def test_an_importer_that_was_inside_the_module_is_a_new_consumer() -> None:
    before = parse_config(toml(("lib", f"{PKG}/*/**", ""), OTHER))
    found = renamed_consumers(Moves({}, before), AFTER, KNOWN, SPLIT_EDGE, OLD_IMPORTS)
    assert found == set()


def test_an_imported_file_that_changed_module_gives_no_known_consumer() -> None:
    before = parse_config(toml(("spare", UTIL, ""), LIB, OLD, OTHER))
    found = renamed_consumers(Moves({}, before), AFTER, KNOWN, SPLIT_EDGE, OLD_IMPORTS)
    assert found == set()


def test_with_consumers_keeps_entries_and_skips_an_unjudged_section() -> None:
    origins = {"lib::old": {"lib::split"}}
    added = with_consumers(KNOWN, origins, BEFORE)
    assert added.sections[CONSUMER_SECTION] == {
        "lib::old": Entry(1),
        "lib::split": Entry(1),
    }
    assert KNOWN.sections[CONSUMER_SECTION] == {"lib::old": Entry(1)}
    unjudged = Baseline(sections={"edges": {}})
    assert with_consumers(unjudged, origins, LISTED) == unjudged


# End to end: check after a split made in agent-practice-sprawl.toml alone ----------------------

FILES = {
    "AGENTS.md": "# a\n",
    f"{PKG}/__init__.py": "",
    f"{PKG}/lib/__init__.py": "",
    UTIL: "VALUE = 1\n",
    f"{PKG}/old/__init__.py": "",
    USER: "from app.lib import util\n",
    f"{PKG}/old/stays.py": "STAYS = 1\n",
    f"{PKG}/other/__init__.py": "",
    THING: "THING = 1\n",
}


def git(root: Path, *args: str) -> None:
    _ = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def fake_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edges: list[list[str]]
) -> None:
    grimp = tmp_path / "grimp.py"
    report = tmp_path / "grimp.json"
    report.write_text(json.dumps({"edges": edges}), encoding="utf-8")
    grimp.write_text(
        f"import sys\nsys.stdout.write(open({str(report)!r}).read())\n",
        encoding="utf-8",
    )
    jscpd = tmp_path / "jscpd.json"
    jscpd.write_text(json.dumps({"duplicates": []}), encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_GRIMP", f"{sys.executable} {grimp}")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", "true")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", f"{sys.executable} {FAKE_TOOL}")
    monkeypatch.setenv("FAKE_TOOL_REPORT", str(jscpd))
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", "true")


def _consumer_lines(
    root: Path, capsys: pytest.CaptureFixture[str], kind: str = "module-consumer"
) -> list[str]:
    main(["check", "--root", str(root), "--no-update"])
    lines = capsys.readouterr().out.splitlines()
    return [line for line in lines if kind in line]


def _split_repo(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    files: Mapping[str, str] = FILES,
) -> Path:
    """A repo with a committed baseline, then ``old/user.py`` split into its
    own module ``split`` in a committed agent-practice-sprawl.toml change."""
    root = git_repo({**files, "agent-practice-sprawl.toml": toml(LIB, OLD, OTHER)})
    fake_tools(tmp_path, monkeypatch, [[USER, UTIL]])
    main(["check", "--update", "--root", str(root)])
    capsys.readouterr()
    git(root, "add", "-A")
    git(root, "commit", "-qm", "baseline")
    (root / "agent-practice-sprawl.toml").write_text(
        toml(LIB, SPLIT, OLD, OTHER), encoding="utf-8"
    )
    git(root, "commit", "-qam", "split user out of old")
    return root


def test_check_after_a_split_in_sprawl_toml_reports_no_renamed_consumer(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _split_repo(git_repo, tmp_path, monkeypatch, capsys)
    assert _consumer_lines(root, capsys) == []
    assert _consumer_lines(root, capsys, "edges") == []


def test_check_out_of_time_traces_no_consumer(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _split_repo(git_repo, tmp_path, monkeypatch, capsys)
    read = moved_consumers.imports_at

    def expired(
        root: Path, commit: str, files: Iterable[str], deadline: Deadline
    ) -> dict[str, frozenset[str]]:
        deadline.ran_out = True
        return read(root, commit, files, deadline)

    monkeypatch.setattr(moved_consumers, "imports_at", expired)
    lines = _consumer_lines(root, capsys, "")
    assert (
        "WARN module-consumer lib::split: new consumer split imports this module"
        in lines
    )
    assert f"INFO {OUT_OF_TIME}" in lines


def test_check_after_a_split_reports_a_module_the_split_file_newly_imports(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _split_repo(git_repo, tmp_path, monkeypatch, capsys)
    fake_tools(tmp_path, monkeypatch, [[USER, UTIL], [USER, THING]])
    assert _consumer_lines(root, capsys) == [
        "WARN module-consumer other::split: new consumer split imports this module"
    ]
