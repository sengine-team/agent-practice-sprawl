"""Write sites read from the ``rules/writes`` matches (plan 2026-12-18-owns-writes-toctou, U2)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from agent_practice_sprawl.astgrep import ASTGREP_ENV, SGCONFIG, Match, run_astgrep
from agent_practice_sprawl.tools import ToolResult
from agent_practice_sprawl.writes.sites import (
    UNRESOLVED,
    WriteSite,
    path_value,
    python_bindings,
    python_repo_module,
    rule_parts,
    rust_absolute,
    rust_crate,
    rust_module,
    rust_uses,
    sql_table,
    string_literal,
    write_sites,
)

SAMPLE = Path(__file__).parent.parent / "fixtures" / "writes-sample"
FILES = (
    "src/w.py",
    "src/w.ts",
    "src/w.tsx",
    "src/w.rs",
    "src/w.cpp",
    "src/w.sh",
    "src/state.rs",
    "src/state.cpp",
)
REPO_FILES = tuple(
    str(p.relative_to(SAMPLE)) for p in sorted(SAMPLE.rglob("*")) if p.is_file()
)

ast_grep_needed = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)

# (path, line, kind, target) for every write site in the fixture.
EXPECTED: tuple[tuple[str, int, str, str], ...] = (
    ("src/w.cpp", 6, "fs", "log.txt"),
    ("src/w.cpp", 8, "fs", "app.log"),
    ("src/w.cpp", 10, "fs", "?"),
    ("src/w.cpp", 11, "fs", "old.txt"),
    ("src/w.cpp", 12, "env", "SPRAWL_HOME"),
    ("src/w.cpp", 13, "env", "SPRAWL_X"),
    ("src/w.cpp", 14, "sql", "runs"),
    ("src/w.cpp", 16, "attr", "state"),
    ("src/w.py", 15, "fs", "log.txt"),
    ("src/w.py", 16, "fs", "?"),
    ("src/w.py", 18, "fs", "data/x.json"),
    ("src/w.py", 19, "fs", ".sprawl/baseline.json"),
    ("src/w.py", 20, "fs", "out/report.txt"),
    ("src/w.py", 21, "fs", "a"),
    ("src/w.py", 23, "fs", "build/cache"),
    ("src/w.py", 24, "fs", "final.json"),
    ("src/w.py", 25, "fs", "dist"),
    ("src/w.py", 26, "fs", "copied"),
    ("src/w.py", 27, "env", "SPRAWL_HOME"),
    ("src/w.py", 28, "env", "SPRAWL_X"),
    ("src/w.py", 29, "env", "?"),
    ("src/w.py", 30, "env", "?"),
    ("src/w.py", 31, "sql", "findings"),
    ("src/w.py", 33, "sql", "runs"),
    ("src/w.py", 36, "attr", "pkg.state"),
    ("src/w.py", 37, "attr", "pkg.config"),
    ("src/w.py", 38, "attr", "pkg.config"),
    ("src/w.rs", 6, "fs", "log.txt"),
    ("src/w.rs", 7, "fs", "?"),
    ("src/w.rs", 8, "fs", "out/report.txt"),
    ("src/w.rs", 10, "fs", "b"),
    ("src/w.rs", 11, "fs", "app.log"),
    ("src/w.rs", 13, "env", "SPRAWL_HOME"),
    ("src/w.rs", 14, "env", "?"),
    ("src/w.rs", 15, "sql", "runs"),
    ("src/w.rs", 17, "attr", "crate::state"),
    ("src/w.sh", 2, "fs", "log.txt"),
    ("src/w.sh", 3, "fs", "?"),
    ("src/w.sh", 5, "fs", "build/cache"),
    ("src/w.sh", 6, "fs", "b.txt"),
    ("src/w.sh", 7, "fs", "out"),
    ("src/w.sh", 8, "fs", "report.txt"),
    ("src/w.sh", 9, "env", "SPRAWL_HOME"),
    ("src/w.sh", 10, "env", "SPRAWL_X"),
    ("src/w.sh", 11, "sql", "findings"),
    ("src/w.ts", 8, "fs", "log.txt"),
    ("src/w.ts", 9, "fs", "?"),
    ("src/w.ts", 10, "fs", "out/report.txt"),
    ("src/w.ts", 12, "fs", "b"),
    ("src/w.ts", 13, "env", "SPRAWL_HOME"),
    ("src/w.ts", 14, "env", "SPRAWL_X"),
    ("src/w.ts", 15, "env", "SPRAWL_Y"),
    ("src/w.ts", 16, "sql", "findings"),
    ("src/w.ts", 17, "sql", "runs"),
    ("src/w.ts", 19, "attr", "src/state"),
    ("src/w.tsx", 5, "fs", "x.txt"),
    ("src/w.tsx", 6, "env", "SPRAWL_TSX"),
)

REGRESSION_FILES = (
    "src/r.py",
    "src/rel.py",
    "src/r.ts",
    "src/r.tsx",
    "src/r.rs",
    "src/r.cpp",
    "src/alias.ts",
    "src/alias.tsx",
    "src/config.rs",
    "src/lib.rs",
    "src/multi.cpp",
    "src/state.rs",
    "src/third.py",
    "src/user.rs",
    "src/state.cpp",
    "src/ns.ts",
    "crates/a/src/lib.rs",
    "crates/a/src/frozen.rs",
    "crates/b/src/lib.rs",
    "crates/b/src/state.rs",
)

# Review b-20261219-0205-b085: one site per case, with the comment naming it.
REGRESSIONS: tuple[tuple[str, int, str, str], ...] = (
    # Review b-20261219-0235-a9b6: statics are keyed by Cargo package, so
    # crates/a's crate::state::LEVEL names nothing (crates/b declares it) and
    # a plain `static` is never a target (crates/a/src/lib.rs lines 4 and 5).
    ("crates/b/src/lib.rs", 4, "attr", "crate::state"),
    # Review b-20261219-0212-05a2: a call through an aliased named fs import
    # reads the argument its fs function writes; readFile writes nothing.
    ("src/alias.ts", 4, "fs", "out"),
    ("src/alias.ts", 5, "fs", "y"),
    ("src/alias.tsx", 3, "fs", "gone.txt"),
    # Review b-20261219-0225-8cca: a root LEVEL does not hide
    # crate::state::LEVEL.
    ("src/lib.rs", 19, "attr", "crate::state"),
    # Both declarators of `static int a = 0, b = 0;` are local. m::c and
    # other::value name no variable a repo file defines (review
    # b-20261219-0235-a9b6 sweep).
    # A namespace variable defined here is local; an extern one that
    # src/state.cpp defines is not.
    ("src/r.cpp", 8, "attr", "local"),
    # A concatenated open() target is unreadable.
    ("src/r.py", 7, "fs", "?"),
    # Two independent writes on one line count twice.
    ("src/r.py", 8, "fs", "a.txt"),
    ("src/r.py", 8, "fs", "a.txt"),
    # Path.mkdir with positional mode and parents.
    ("src/r.py", 9, "fs", "x"),
    # `import pkg.state as st` binds st; `os.sep = ...` is a stdlib module.
    ("src/r.py", 10, "attr", "pkg.state"),
    # A lowercase static through a path; self:: is this module.
    ("src/r.rs", 3, "attr", "crate::config"),
    # Review b-20261219-0225-8cca: dependency::LEVEL has no repo declaration
    # and gives no site (r.rs line 9).
    # Named fs/promises rename and aliased unlink; a local writeFile is not fs.
    ("src/r.ts", 5, "fs", "b"),
    ("src/r.ts", 6, "fs", "gone.txt"),
    ("src/r.tsx", 4, "fs", "gone.txt"),
    # Review b-20261219-0225-8cca: a relative import resolves from the
    # importing file; `from . import missing` names no repo file.
    # Review b-20261219-0235-a9b6: `from .pkg.missing import gone` reads a
    # missing module under an existing package and gives no site.
    ("src/rel.py", 8, "attr", ".pkg.state"),
    # Review b-20261219-0235-a9b6 sweep: a namespace import of a missing or
    # out-of-repo TypeScript file gives no site (src/ns.ts).
    # Review b-20261219-0212-05a2: requests and yaml are not repo modules.
    # Review b-20261219-0225-8cca: tests/fixtures/requests.py does not make
    # `import requests` a repo module from src/third.py.
    ("src/third.py", 9, "attr", "pkg.state"),
    # Writes through use, a use alias, a use list, crate:: and super:: reach
    # statics in other files; lib.rs and state.rs write only their own.
    ("src/user.rs", 7, "attr", "crate::state"),
    ("src/user.rs", 8, "attr", "crate::state"),
    ("src/user.rs", 9, "attr", "crate::state"),
    ("src/user.rs", 10, "attr", "crate"),
    ("src/user.rs", 11, "attr", "crate::state"),
)

SQL_CALLS = ("execute", "executemany", "executescript", "exec", "query", "run")


@pytest.fixture(scope="module")
def sample_matches() -> list[Match]:
    found = run_astgrep(SAMPLE, list(FILES), SGCONFIG)
    assert not isinstance(found, ToolResult), found
    return found


@ast_grep_needed
def test_fixture_sites(sample_matches: list[Match]) -> None:
    sites = write_sites(sample_matches, SQL_CALLS, REPO_FILES)
    assert [(s.path, s.line, s.kind, s.target) for s in sites] == list(EXPECTED)


@ast_grep_needed
def test_review_regressions() -> None:
    found = run_astgrep(SAMPLE, list(REGRESSION_FILES), SGCONFIG)
    assert not isinstance(found, ToolResult), found
    sites = write_sites(found, SQL_CALLS, REPO_FILES)
    assert [(s.path, s.line, s.kind, s.target) for s in sites] == list(REGRESSIONS)


@ast_grep_needed
def test_sql_calls_limit_the_callees(sample_matches: list[Match]) -> None:
    sites = write_sites(sample_matches, ("run",), REPO_FILES)
    sql = {(s.path, s.line) for s in sites if s.kind == "sql"}
    assert sql == {("src/w.ts", 16), ("src/w.sh", 11)}


def match(rule: str, path: str = "a.py", line: int = 1, **captures: str) -> Match:
    return Match(rule=rule, path=path, line=line, captures=captures)


def test_rule_parts() -> None:
    assert rule_parts("write-fs-python") == ("fs", "python")
    assert rule_parts("write-nsimport-tsx") == ("nsimport", "tsx")
    assert rule_parts("import-python") is None
    assert rule_parts("write-fs") is None


@pytest.mark.parametrize(
    ("text", "body"),
    [
        ('"a.txt"', "a.txt"),
        ("'a.txt'", "a.txt"),
        ('r"a.txt"', "a.txt"),
        ('b"a"', "a"),
        ('"""x"""', "x"),
        ("`a.txt`", "a.txt"),
        ('r#"a"#', "a"),
        ('f"{x}.txt"', None),
        ('"out/" + name + ".txt"', None),
        ("`${x}.txt`", None),
        ("name", None),
        ("", None),
    ],
)
def test_string_literal(text: str, body: str | None) -> None:
    assert string_literal(text) == body


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ('Path("a") / "b" / "c.txt"', "a/b/c.txt"),
        ('pathlib.Path("a")', "a"),
        ('Path::new("x/y")', "x/y"),
        ("Path(ROOT) / 'x'", "root/x"),
        ("ROOT", "root"),
        ('Path(name) / "x"', None),
        ("UNKNOWN", None),
        ('base / "x"', None),
    ],
)
def test_path_value(text: str, value: str | None) -> None:
    assert path_value(text, {"ROOT": "root"}) == value


@pytest.mark.parametrize(
    ("statement", "table"),
    [
        ('"INSERT INTO findings VALUES (1)"', "findings"),
        ('"insert or replace into Runs (x) values (1)"', "runs"),
        ('"REPLACE INTO t VALUES (1)"', "t"),
        ('"UPDATE main.runs SET x = 1"', "main.runs"),
        ('"DELETE FROM `old`"', "old"),
        ('"CREATE TABLE IF NOT EXISTS runs (id int)"', "runs"),
        ('"drop view v"', "v"),
        ('"ALTER TABLE runs ADD x int"', "runs"),
        ('"CREATE INDEX i ON runs (x)"', UNRESOLVED),
    ],
)
def test_sql_table(statement: str, table: str) -> None:
    assert sql_table(statement) == table


def test_python_bindings() -> None:
    imports = [
        match("import-python", M="a.b"),
        match("import-python", M="pkg", NAMES="one,two as second,*"),
        match("import-python", M=".", NAMES="sibling"),
    ]
    assert python_bindings(imports) == {
        "a.b": "a.b",
        "one": "pkg.one",
        "second": "pkg.two",
        "sibling": ".sibling",
    }


def test_attr_write_on_unbound_name_is_no_site() -> None:
    sites = write_sites(
        [
            match("import-python", M="pkg", NAMES="state"),
            match("write-attr-python", line=2, OBJ="state"),
            match("write-attr-python", line=3, OBJ="local"),
            match("write-attr-python", line=4, OBJ="state.inner"),
            match("write-attr-ts", path="ui/a.ts", line=5, OBJ="local"),
        ],
        SQL_CALLS,
        ("pkg/state.py",),
    )
    assert sites == [
        WriteSite("a.py", 2, "attr", "pkg.state"),
        WriteSite("a.py", 4, "attr", "pkg.state.inner"),
    ]


def test_constants_are_per_file() -> None:
    sites = write_sites(
        [
            match("write-const-python", path="a.py", NAME="OUT", VAL='"out.txt"'),
            match("write-const-python", path="a.py", NAME="DIR", VAL='Path(OUT) / "x"'),
            match("write-fs-python", path="a.py", line=2, T="OUT"),
            match("write-fs-python", path="a.py", line=3, T="DIR"),
            match("write-fs-python", path="b.py", line=4, T="OUT"),
        ],
        SQL_CALLS,
        ("pkg/state.py",),
    )
    assert [(s.path, s.target) for s in sites] == [
        ("a.py", "out.txt"),
        ("a.py", "out.txt/x"),
        ("b.py", UNRESOLVED),
    ]


@pytest.mark.parametrize(
    ("command", "target"),
    [
        ("rm -rf build", "build"),
        ("cp -r a 'dest dir'", "dest dir"),
        ("touch $FILE", UNRESOLVED),
        ("mkdir -p", UNRESOLVED),
        ("tee 'unclosed", UNRESOLVED),
        ("rm ./x/../y", "y"),
        ("rm .", UNRESOLVED),
    ],
)
def test_bash_command_targets(command: str, target: str) -> None:
    name = command.split()[0]
    sites = write_sites(
        [match("write-fs-bash", path="a.sh", F=name, CMD=command)], SQL_CALLS, ()
    )
    assert [s.target for s in sites] == [target]


@pytest.mark.parametrize(
    ("module", "importer", "roots", "owned"),
    [
        ("pkg.state", "src/a.py", (), True),
        ("pkg.state.inner", "src/a.py", (), False),
        ("pkg.missing", "src/a.py", (), False),
        (".pkg.missing", "src/a.py", (), False),
        ("...pkg", "src/a.py", (), False),
        ("..", "src/pkg/sub/a.py", (), True),
        ("pkg.state", "tools/a.py", (), True),
        ("requests", "src/a.py", (), False),
        ("requests", "tests/fixtures/a.py", (), True),
        ("fixtures.requests", "lib/a.py", ("tests",), True),
        (".pkg.state", "src/a.py", (), True),
        (".missing", "src/a.py", (), False),
        ("..state", "src/a/b.py", (), False),
        ("..state", "src/pkg/a/b.py", (), True),
        (".", "src/pkg/a.py", (), True),
    ],
)
def test_python_repo_module(
    module: str, importer: str, roots: tuple[str, ...], owned: bool
) -> None:
    files = {"src/pkg/__init__.py", "src/pkg/state.py", "tests/fixtures/requests.py"}
    assert python_repo_module(module, importer, files, roots) is owned


@pytest.mark.parametrize(
    ("path", "crate"),
    [
        ("crates/a/src/lib.rs", "crates/a"),
        ("crates/a/src/x/y.rs", "crates/a"),
        ("crates/b/build.rs", "crates/b"),
        ("tools/c/src/lib.rs", "tools/c"),
        ("src/lib.rs", ""),
    ],
)
def test_rust_crate(path: str, crate: str) -> None:
    files = {"crates/a/Cargo.toml", "crates/b/Cargo.toml"}
    assert rust_crate(path, files) == crate


def test_rust_statics_of_two_crates_stay_apart() -> None:
    files = ("a/Cargo.toml", "b/Cargo.toml")
    sites = write_sites(
        [
            match("write-static-rust", path="a/src/state.rs", NAME="LEVEL"),
            match("write-static-rust", path="b/src/state.rs", NAME="LEVEL"),
            match(
                "write-attr-rust", path="a/src/lib.rs", OBJ="crate::state", ATTR="LEVEL"
            ),
            match(
                "write-attr-rust", path="c/src/lib.rs", OBJ="crate::state", ATTR="LEVEL"
            ),
        ],
        SQL_CALLS,
        files,
    )
    assert sites == [WriteSite("a/src/lib.rs", 1, "attr", "crate::state")]


def test_python_alias_and_missing_sources() -> None:
    files = ("pkg/__init__.py", "pkg/state.py")
    sites = write_sites(
        [
            match("import-python", M="pkg", NAMES="state, gone"),
            match("import-python", M="other", NAMES="state as ostate"),
            match("write-alias-python", M="pkg.state", OBJ="st"),
            match("write-alias-python", M="pkg.gone", OBJ="gn"),
            match("write-attr-python", line=2, OBJ="state"),
            match("write-attr-python", line=3, OBJ="gone"),
            match("write-attr-python", line=4, OBJ="ostate"),
            match("write-attr-python", line=5, OBJ="st"),
            match("write-attr-python", line=6, OBJ="gn"),
        ],
        SQL_CALLS,
        files,
    )
    assert [(s.line, s.target) for s in sites] == [
        (2, "pkg.state"),
        (3, "pkg.gone"),
        (5, "pkg.state"),
    ]


def test_rust_uses() -> None:
    assert rust_uses("crate::{state::{self, LEVEL as L}, x::*, y::_z as _}") == {
        "state": ["crate", "state"],
        "L": ["crate", "state", "LEVEL"],
    }
    assert rust_uses("super::a::B") == {"B": ["super", "a", "B"]}


@pytest.mark.parametrize(
    ("path", "module"),
    [
        ("src/lib.rs", ["crate"]),
        ("src/main.rs", ["crate"]),
        ("crates/x/src/a/mod.rs", ["crate", "a"]),
        ("src/a/b.rs", ["crate", "a", "b"]),
        ("b.rs", ["crate", "b"]),
    ],
)
def test_rust_module(path: str, module: list[str]) -> None:
    assert rust_module(path) == module


@pytest.mark.parametrize(
    ("segments", "here", "resolved"),
    [
        (["self", "X"], ["crate", "a"], ["crate", "a", "X"]),
        (["super", "b"], ["crate", "a"], ["crate", "b"]),
        (["super", "super", "b"], ["crate", "a", "c"], ["crate", "b"]),
        (["super", "b"], ["crate"], ["crate", "b"]),
        (["crate", "b"], ["crate", "a"], ["crate", "b"]),
    ],
)
def testrust_absolute(
    segments: list[str], here: list[str], resolved: list[str]
) -> None:
    assert rust_absolute(segments, here) == resolved
