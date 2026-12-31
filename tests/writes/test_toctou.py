"""Check-then-write races from the ``rules/toctou`` guards (plan 2026-12-18-owns-writes-toctou, U5)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from agent_practice_sprawl.readers.astgrep import ASTGREP_ENV, SGCONFIG, run_astgrep
from agent_practice_sprawl.readers.matches import Match
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.writes.guarded_calls import (
    normalize,
    operation,
    rule_for,
    written,
)
from agent_practice_sprawl.writes.toctou import (
    FIXES,
    TOCTOU,
    toctou_counts,
    toctou_detail,
)

SAMPLE = Path(__file__).parent.parent / "fixtures" / "toctou-sample"
FILES = ("src/t.py", "src/t.ts", "src/t.rs", "src/t.cpp", "src/t.sh")

ast_grep_needed = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


# Every race in the fixture. Each file also holds the fixed form of each race,
# a check that only chooses a message, and a check on a fresh temporary
# folder; none of those may appear. Rust has no access() to test.
EXPECTED: dict[str, int] = {
    f"src/t.{ext}::toctou-{rule}::{function}": 1
    for ext, rule, function in (
        ("cpp", "access", "access_it"),
        ("cpp", "create", "create"),
        ("cpp", "create", "create_after_return"),
        ("cpp", "delete", "remove_it"),
        ("cpp", "mkdir", "make_dir"),
        ("cpp", "replace", "replace_it"),
        ("py", "access", "access"),
        ("py", "create", "create"),
        ("py", "create", "create_after_return"),
        ("py", "delete", "delete"),
        ("py", "mkdir", "make_dir"),
        ("py", "replace", "replace"),
        ("rs", "create", "create"),
        ("rs", "create", "create_after_return"),
        ("rs", "delete", "delete"),
        ("rs", "mkdir", "make_dir"),
        ("rs", "replace", "replace"),
        ("sh", "access", "append"),
        ("sh", "create", "create"),
        ("sh", "delete", "delete"),
        ("sh", "mkdir", "make_dir"),
        ("sh", "replace", "replace"),
        ("ts", "access", "access"),
        ("ts", "create", "create"),
        ("ts", "create", "createAfterReturn"),
        ("ts", "delete", "remove"),
        ("ts", "mkdir", "makeDir"),
        ("ts", "replace", "replace"),
    )
}


def scan(root: Path, files: list[str]) -> list[Match]:
    found = run_astgrep(root, files, SGCONFIG)
    assert not isinstance(found, ToolResult), found
    return found


@pytest.fixture(scope="module")
def sample_matches() -> list[Match]:
    return scan(SAMPLE, list(FILES))


@ast_grep_needed
def test_fixture_races(sample_matches: list[Match]) -> None:
    assert toctou_counts(sample_matches) == EXPECTED


@ast_grep_needed
def test_skipped_files_are_not_judged(sample_matches: list[Match]) -> None:
    counts = toctou_counts(sample_matches, {"src/t.py", "src/t.sh"})
    assert counts == {
        k: v for k, v in EXPECTED.items() if not k.startswith(("src/t.py", "src/t.sh"))
    }


@ast_grep_needed
def test_match_records_its_last_line(sample_matches: list[Match]) -> None:
    funcs = {
        m.captures["NAME"]: m for m in sample_matches if m.rule == "toctou-func-python"
    }
    assert (funcs["create"].line, funcs["create"].end_line) == (7, 10)


@ast_grep_needed
def test_key_survives_a_line_added_above(tmp_path: Path) -> None:
    source = (SAMPLE / "src/t.py").read_text(encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src/t.py").write_text(
        "# a new first line\n\n" + source, encoding="utf-8"
    )
    moved = toctou_counts(scan(tmp_path, ["src/t.py"]))
    assert moved == {k: v for k, v in EXPECTED.items() if k.startswith("src/t.py")}


@ast_grep_needed
def test_guard_outside_a_function_is_keyed_by_line(tmp_path: Path) -> None:
    (tmp_path / "top.py").write_text(
        'import os\n\nif os.path.exists("x"):\n    os.remove("x")\n', encoding="utf-8"
    )
    assert toctou_counts(scan(tmp_path, ["top.py"])) == {"top.py::toctou-delete::3": 1}


@ast_grep_needed
def test_write_on_another_path_is_no_race(tmp_path: Path) -> None:
    (tmp_path / "other.py").write_text(
        "import os\n\n\ndef f(a, b):\n    if not os.path.exists(a):\n"
        '        open(b, "w").close()\n',
        encoding="utf-8",
    )
    assert toctou_counts(scan(tmp_path, ["other.py"])) == {}


@ast_grep_needed
def test_write_after_the_branch_is_no_race(tmp_path: Path) -> None:
    (tmp_path / "after.py").write_text(
        "import os\n\n\ndef f(p):\n    if not os.path.exists(p):\n"
        '        print("new")\n    open(p, "a").close()\n',
        encoding="utf-8",
    )
    assert toctou_counts(scan(tmp_path, ["after.py"])) == {}


@pytest.mark.parametrize(
    ("text", "plain"),
    [
        ("path", "path"),
        ("Path(path)", "path"),
        ("pathlib.Path( out )", "out"),
        ("Path::new(&p)", "p"),
        ("std::path::PathBuf::from(p)", "p"),
        ("&p", "p"),
        ('"$1"', '"$1"'),
    ],
)
def test_normalize(text: str, plain: str) -> None:
    assert normalize(text) == plain


@pytest.mark.parametrize(
    ("callee", "op"),
    [
        ("os.makedirs", "mkdir"),
        ("fs::create_dir_all", "mkdir"),
        ("fs.mkdirSync", "mkdir"),
        ("mkdir", "mkdir"),
        ("os.remove", "delete"),
        ("Path(p).unlink", "delete"),
        ("fs::remove_file", "delete"),
        ("rm", "delete"),
        ("open", "write"),
        ("fs.writeFileSync", "write"),
        ("", "write"),
    ],
)
def test_operation(callee: str, op: str) -> None:
    assert operation(callee) == op


@pytest.mark.parametrize(
    ("state", "op", "rule"),
    [
        ("absent", "write", "toctou-create"),
        ("absent", "mkdir", "toctou-mkdir"),
        ("absent", "delete", None),
        ("present", "delete", "toctou-delete"),
        ("present", "write", "toctou-replace"),
        ("present", "mkdir", None),
        ("access", "write", "toctou-access"),
        ("access", "delete", "toctou-access"),
    ],
)
def test_rule_for(state: str, op: str, rule: str | None) -> None:
    assert rule_for(state, op) == rule


def test_written_reads_the_command_arguments() -> None:
    match = Match("write-fs-bash", "a.sh", 1, {"F": "mv", "CMD": 'mv "$a" "$b"'})
    assert written(match) == frozenset({'"$a"', '"$b"'})


def test_unknown_guard_rules_are_ignored() -> None:
    matches = [
        Match("toctou-sideways-branch-python", "a.py", 1, {"P": "p"}, end_line=2),
        Match("write-fs-python", "a.py", 2, {"F": "open", "T": "p"}),
    ]
    assert toctou_counts(matches) == {}


def test_detail_names_the_fix() -> None:
    detail = toctou_detail(TOCTOU, "a.py::toctou-mkdir::f", 1, "none")
    assert detail is not None
    assert FIXES["toctou-mkdir"] in detail
    assert toctou_detail("edges", "a.py::toctou-mkdir::f", 1, "none") is None
