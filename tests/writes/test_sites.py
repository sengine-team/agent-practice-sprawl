"""Write sites read from the ``rules/writes`` matches (plan 2026-12-18-owns-writes-toctou, U2)."""

from __future__ import annotations

import os
import random
import shutil
import time
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest
from agent_practice_sprawl.astgrep import ASTGREP_ENV, SGCONFIG, Match, run_astgrep
from agent_practice_sprawl.tools import ToolResult
from agent_practice_sprawl.writes.lexical import Lexical, python_bindings, rust_uses
from agent_practice_sprawl.writes.rust_paths import (
    rust_absolute,
    rust_crate,
    rust_module,
    rust_target,
)
from agent_practice_sprawl.writes.sites import (
    UNRESOLVED,
    WriteSite,
    path_value,
    python_repo_module,
    rule_parts,
    sql_table,
    string_literal,
    write_sites,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

SAMPLE = Path(__file__).parent.parent / "fixtures" / "writes-sample"
REPO_FILES = tuple(
    str(p.relative_to(SAMPLE)) for p in sorted(SAMPLE.rglob("*")) if p.is_file()
)
FILES = tuple(
    f for f in REPO_FILES if "/w." in f or f in ("src/state.rs", "src/state.cpp")
)

ast_grep_needed = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)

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

_NOT_REGRESSIONS = ("toml", "/pkg/", "state.ts", "/w.", "requests")
REGRESSION_FILES = tuple(
    f for f in REPO_FILES if not any(p in f for p in _NOT_REGRESSIONS)
)

REGRESSIONS: tuple[tuple[str, int, str, str], ...] = (
    # b-20261219-0235-a9b6: plain statics, cross-package references and
    # references between distinct Cargo targets within a package are excluded.
    ("crates/b/src/lib.rs", 4, "attr", "crate::state"),
    # Aliased fs imports pick the destination argument. readFile writes nothing.
    ("src/alias.ts", 4, "fs", "out"),
    ("src/alias.ts", 5, "fs", "y"),
    ("src/alias.tsx", 3, "fs", "gone.txt"),
    # b-20261219-0244-9aac: resolve equal leaves by full namespace path.
    ("src/leaf_use.cpp", 2, "attr", "a::inner"),
    ("src/leaf_use.cpp", 3, "attr", "b::inner"),
    # A root LEVEL does not hide crate::state::LEVEL.
    ("src/lib.rs", 19, "attr", "crate::state"),
    ("src/nested_use.cpp", 2, "attr", "outer::inner"),
    # Both static declarators a and b are local. m::c and other::value are undefined.
    # Exclude local definitions but keep externs defined by state.cpp.
    ("src/r.cpp", 8, "attr", "local"),
    ("src/r.py", 7, "fs", "?"),
    # Two independent writes on one line count twice.
    ("src/r.py", 8, "fs", "a.txt"),
    ("src/r.py", 8, "fs", "a.txt"),
    ("src/r.py", 9, "fs", "x"),
    # `import pkg.state as st` binds st; `os.sep = ...` is a stdlib module.
    ("src/r.py", 10, "attr", "pkg.state"),
    ("src/r.rs", 3, "attr", "crate::config"),
    # dependency::LEVEL has no repo declaration (r.rs line 9).
    # Named fs/promises rename and aliased unlink; a local writeFile is not fs.
    ("src/r.ts", 5, "fs", "b"),
    ("src/r.ts", 6, "fs", "gone.txt"),
    ("src/r.tsx", 4, "fs", "gone.txt"),
    # Only repo-local modules resolve, relative to the importing file.
    ("src/rel.py", 8, "attr", ".pkg.state"),
    # Fixture-only packages cannot satisfy imports from src.
    ("src/third.py", 9, "attr", "pkg.state"),
    # Rust imports and qualified paths reach statics outside the declaring file.
    ("src/user.rs", 7, "attr", "crate::state"),
    ("src/user.rs", 8, "attr", "crate::state"),
    ("src/user.rs", 9, "attr", "crate::state"),
    ("src/user.rs", 10, "attr", "crate"),
    ("src/user.rs", 11, "attr", "crate::state"),
)

SQL_CALLS = ("execute", "executemany", "executescript", "exec", "query", "run")


def _sources(name: str) -> list[str]:
    """One TypeScript source per line of a ``ts-fs-sources`` file."""
    return (SAMPLE.parent / "ts-fs-sources" / name).read_text().splitlines()


def _scan(root: Path, paths: list[str]) -> list[Match]:
    found = run_astgrep(root, paths, SGCONFIG)
    assert not isinstance(found, ToolResult), found
    return found


@pytest.fixture(scope="module")
def sample_matches() -> list[Match]:
    return _scan(SAMPLE, list(FILES))


def _scan_each(root: Path, paths: list[str], sources: Sequence[str]) -> list[Match]:
    for path, source in zip(paths, sources, strict=True):
        (root / path).parent.mkdir(exist_ok=True)
        (root / path).write_text(source, encoding="utf-8")
    return _scan(root, paths)


@ast_grep_needed
def test_fixture_sites(sample_matches: list[Match]) -> None:
    sites = write_sites(sample_matches, SQL_CALLS, REPO_FILES)
    assert [(s.path, s.line, s.kind, s.target) for s in sites] == list(EXPECTED)


@ast_grep_needed
def test_review_regressions() -> None:
    found = _scan(SAMPLE, list(REGRESSION_FILES))
    sites = write_sites(found, SQL_CALLS, REPO_FILES)
    assert [(s.path, s.line, s.kind, s.target) for s in sites] == list(REGRESSIONS)


@ast_grep_needed
def test_sql_calls_limit_the_callees(sample_matches: list[Match]) -> None:
    sites = write_sites(sample_matches, ("run",), REPO_FILES)
    sql = {(s.path, s.line) for s in sites if s.kind == "sql"}
    assert sql == {("src/w.ts", 16), ("src/w.sh", 11)}


def match(rule: str, path: str = "a.py", line: int = 1, **captures: str) -> Match:
    return Match(rule, path, line, captures, byte_range=(line * 10, line * 10 + 1))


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


def _attr_refs(*names: str) -> list[Match]:
    return [match("write-attr-python", line=i, OBJ=n) for i, n in enumerate(names, 2)]


def test_attr_write_on_unbound_name_is_no_site() -> None:
    records = [match("import-python", M="pkg", NAMES="state")]
    records.extend(_attr_refs("state", "local", "state.inner"))
    records.append(match("write-attr-ts", "ui/a.ts", 5, OBJ="local"))
    sites = write_sites(records, SQL_CALLS, ("pkg/state.py",))
    assert sites == [
        WriteSite("a.py", 2, "attr", "pkg.state"),
        WriteSite("a.py", 4, "attr", "pkg.state.inner"),
    ]


def test_constants_are_per_file() -> None:
    records = [
        match("write-const-python", NAME="OUT", VAL='"out.txt"'),
        match("write-const-python", NAME="DIR", VAL='Path(OUT) / "x"'),
        match("write-fs-python", "a.py", 2, T="OUT"),
        match("write-fs-python", "a.py", 3, T="DIR"),
        match("write-fs-python", "b.py", 4, T="OUT"),
    ]
    sites = write_sites(records, SQL_CALLS, ("pkg/state.py",))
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


@pytest.mark.parametrize(
    ("path", "target"),
    [
        ("pkg/src/lib.rs", "pkg:lib"),
        ("pkg/src/state.rs", "pkg:lib"),
        ("pkg/src/main.rs", "pkg:bin:main"),
        ("pkg/src/bin/tool.rs", "pkg:bin:tool"),
        ("pkg/src/bin/tool/main.rs", "pkg:bin:tool"),
        ("binpkg/src/main.rs", "binpkg:bin:main"),
        ("binpkg/src/state.rs", "binpkg:bin:main"),
        ("pkg/build.rs", "pkg:build"),
        ("pkg/examples/demo.rs", "pkg:example:demo"),
        ("pkg/tests/it.rs", "pkg:test:it"),
        ("pkg/benches/b.rs", "pkg:bench:b"),
        ("src/lib.rs", ":lib"),
    ],
)
def test_rust_target(path: str, target: str) -> None:
    files = {
        "pkg/Cargo.toml",
        "pkg/src/lib.rs",
        "pkg/src/main.rs",
        "binpkg/Cargo.toml",
        "binpkg/src/main.rs",
    }
    assert rust_target(path, files) == target


def _static(file: str, **captures: str) -> Match:
    return match("write-static-rust", file, NAME="LEVEL", **captures)


def _state(file: str, line: int = 1) -> Match:
    return match("write-attr-rust", file, line, OBJ="crate::state", ATTR="LEVEL")


def test_rust_statics_of_two_crates_stay_apart() -> None:
    files = ("a/Cargo.toml", "b/Cargo.toml")
    refs = [_state("a/src/lib.rs"), _state("c/src/lib.rs")]
    defs = [_static(f"{root}/src/state.rs") for root in ("a", "b")]
    assert write_sites(defs + refs, SQL_CALLS, files) == [
        WriteSite("a/src/lib.rs", 1, "attr", "crate::state")
    ]


def test_rust_statics_of_lib_and_bin_stay_apart() -> None:
    files = ("pkg/Cargo.toml", "pkg/src/lib.rs", "pkg/src/main.rs")
    defs = [_static(file, MOD="state") for file in files[1:]]
    refs = [_state(files[1], 5), _state("pkg/src/other.rs", 2)]
    assert write_sites(defs + refs, SQL_CALLS, files) == [
        WriteSite("pkg/src/other.rs", 2, "attr", "crate::state")
    ]


def test_cpp_nested_namespaces_keep_the_full_path() -> None:
    namespaces = [("def.cpp", "outer"), ("a.cpp", "a"), ("b.cpp", "b")]
    matches: list[Match] = []
    for line, (file, name) in enumerate(namespaces, start=1):
        inner = "namespace inner {\nint level = 0;\n}"
        outer = f"namespace {name} {{\n{inner}\n}}"
        matches.append(match("write-ns-cpp", file, 1, NS=name, DEF=outer))
        matches.append(match("write-ns-cpp", file, 2, NS="inner", DEF=inner))
        matches.append(match("write-nsvar-cpp", file, 3, OBJ="inner", ATTR="level"))
        attr = match("write-attr-cpp", "use.cpp", line, OBJ=name, ATTR="inner::level")
        matches.append(attr)
    sites = write_sites(matches, SQL_CALLS, ("def.cpp", "use.cpp", "a.cpp", "b.cpp"))
    assert sites == [
        WriteSite("use.cpp", line, "attr", f"{name}::inner")
        for line, (_, name) in enumerate(namespaces, 1)
    ]


def test_python_alias_and_missing_sources() -> None:
    files = ("pkg/__init__.py", "pkg/state.py")
    imports = [
        match("import-python", M="pkg", NAMES="state, gone"),
        match("import-python", M="other", NAMES="state as ostate"),
        match("write-alias-python", M="pkg.state", OBJ="st"),
        match("write-alias-python", M="pkg.gone", OBJ="gn"),
    ]
    refs = _attr_refs("state", "gone", "ostate", "st", "gn")
    sites = write_sites(imports + refs, SQL_CALLS, files)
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
        ("src/bin/tool.rs", ["crate"]),
        ("src/bin/tool/main.rs", ["crate"]),
        ("src/bin/tool/state.rs", ["crate", "state"]),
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
def test_rust_absolute(
    segments: list[str], here: list[str], resolved: list[str]
) -> None:
    assert rust_absolute(segments, here) == resolved


def _scan_source(tmp_path: Path, path: str, source: str) -> list[Match]:
    file = tmp_path / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(source, encoding="utf-8")
    return _scan(tmp_path, [path])


@ast_grep_needed
def test_python_lexical_bindings(tmp_path: Path) -> None:
    path = "app.py"
    matches = _scan_source(
        tmp_path,
        path,
        """import state as shared
def parameter(shared):
    shared.level = 1
def local():
    shared.level = 2
    shared = object()
def genuine():
    shared.level = 3
def nested_import():
    import state as private
    private.level = 4
def sibling():
    private.level = 5
def case_capture(subject):
    match subject:
        case shared: shared.level = 6
try: import state
except ImportError: state = None
state.level = 7
""",
    )
    assert write_sites(matches, (), ("state.py",)) == [
        WriteSite(path, 8, "attr", "state"),
        WriteSite(path, 11, "attr", "state"),
        WriteSite(path, 19, "attr", "state"),
    ]


@ast_grep_needed
def test_rust_lexical_bindings(tmp_path: Path) -> None:
    path = "src/lib.rs"
    files = (path, "src/state.rs", "src/inner/state.rs")
    matches = [match("write-static-rust", file, NAME="LEVEL") for file in files[1:]]
    source = """mod state;
fn genuine() { unsafe { use crate::state::LEVEL as L; L = 1; } }
fn sibling() { unsafe { L = 2; } }
fn blocks() { unsafe { { use crate::state::LEVEL as L; L = 3; } L = 4; } }
mod inner { use super::state::LEVEL as L; fn bump() { unsafe { L = 5;
    self::state::LEVEL = 6; } } }
"""
    matches += _scan_source(tmp_path, path, source)
    expected = [WriteSite(path, line, "attr", "crate::state") for line in (2, 4, 5)]
    expected.append(WriteSite(path, 6, "attr", "crate::inner::state"))
    assert write_sites(matches, (), files) == expected
    for missing, survivors in (("self::state", 3), ("inner", 0)):
        incomplete = [
            replace(m, byte_range=None) if missing in m.captures.values() else m
            for m in matches
        ]
        assert write_sites(incomplete, (), files) == expected[:survivors]


ts_grammars = pytest.mark.parametrize(
    "suffix", [pytest.param(ext, marks=ast_grep_needed) for ext in ("ts", "tsx")]
)


@ts_grammars
@pytest.mark.parametrize(
    ("enclosing", "body", "sibling"),
    [
        ("", "class C { static", "static { remove('next'); } }"),
        ("function enclosing()", "class C { static", "static { remove('next'); } }"),
        ("", "namespace N", "namespace S { remove('next'); }"),
        ("namespace Outer", "export namespace N", "namespace S { remove('next'); }"),
        ("", "module N", "module S { remove('next'); }"),
    ],
)
def test_ts_lexical_bindings(
    tmp_path: Path, suffix: str, enclosing: str, body: str, sibling: str
) -> None:
    path = f"app.{suffix}"
    source = (
        """import { rm as remove } from "node:fs";
import * as fs from "node:fs";
import * as state from "./state";
function shadow(remove: any, state: any, fs: any) {
    remove("wrong");
    state.level = 1;
    fs.writeFileSync("wrong", "x");
}
function genuine(name: string) {
    remove("real");
    state.level = 2;
    fs.writeFileSync(name, "x");
}
function blocks() {
    { const remove = local; remove("wrong"); }
    remove("outside");
}
function hoisted(x = remove("default")) {
    remove("wrong");
    { var remove = local; }
}
function destructured({ fs = local }: any) {
    fs.writeFileSync("wrong", "x");
}
import { promises as fsp } from "node:fs"; fsp.writeFile("promise", "x");
for (/* comment */ let {remove} of fns) { remove("loop"); }
try {} catch ({remove}) { remove("catch"); }
const named = function remove() { remove("recursive"); };
import { promises } from "node:fs"; promises.writeFile("unaliased", "x");
const C = class fs { f() { fs.rmSync("class"); } };
fs.rmSync("sibling");
"""
        + (f"{enclosing} {{ " if enclosing else "")
        + f"""{body} {{
    remove("early"); {{ var remove = local; }} remove("local"); }}
    {sibling}
remove("after-scope");
"""
        + ("}" if enclosing else "")
    )
    matches = _scan_source(tmp_path, path, source)
    raw_fs = [m for m in matches if m.rule == f"write-fs-{suffix}"]
    assert sorted((m.line, m.captures) for m in raw_fs) == [
        (7, {"F": "fs.writeFileSync", "T": '"wrong"'}),
        (12, {"F": "fs.writeFileSync", "T": "name"}),
        (23, {"F": "fs.writeFileSync", "T": '"wrong"'}),
        (25, {"F": "fsp.writeFile", "T": '"promise"'}),
        (29, {"F": "promises.writeFile", "T": '"unaliased"'}),
        (30, {"F": "fs.rmSync", "T": '"class"'}),
        (31, {"F": "fs.rmSync", "T": '"sibling"'}),
    ]
    expected = [
        WriteSite(path, 10, "fs", "real"),
        WriteSite(path, 11, "attr", "state"),
        WriteSite(path, 12, "fs", "?"),
        WriteSite(path, 16, "fs", "outside"),
        WriteSite(path, 18, "fs", "default"),
        WriteSite(path, 25, "fs", "promise"),
        WriteSite(path, 29, "fs", "unaliased"),
        WriteSite(path, 31, "fs", "sibling"),
        WriteSite(path, 34, "fs", "next"),
        WriteSite(path, 35, "fs", "after-scope"),
    ]
    assert write_sites(matches, (), ("state.ts",)) == expected


@ts_grammars
def test_ts_same_line_bindings(tmp_path: Path, suffix: str) -> None:
    path = f"app.{suffix}"
    source = """import { rm as remove } from "fs";
function genuine() { remove("real"); } function shadow(remove: any) { remove("real"); }
"""
    matches = _scan_source(tmp_path, path, source)
    calls = (m for m in matches if m.rule == f"write-call-{suffix}")
    genuine, shadow = sorted(calls, key=lambda m: m.byte_range or (-1, -1))
    assert genuine.line == shadow.line == 2
    assert genuine.captures == shadow.captures
    assert None not in (genuine.byte_range, shadow.byte_range)
    assert genuine.byte_range != shadow.byte_range
    expected = [WriteSite(path, 2, "fs", "real")]
    assert write_sites(matches, (), ()) == expected
    helpers = [m for m in matches if m.rule != f"write-call-{suffix}"]
    assert write_sites([*helpers, genuine], (), ()) == expected
    assert write_sites([*helpers, shadow], (), ()) == []
    for kind in ("scope", "call", "fsimport"):
        without_range = [
            replace(m, byte_range=None) if m.rule == f"write-{kind}-{suffix}" else m
            for m in matches
        ]
        assert write_sites(without_range, (), ()) == []


@ast_grep_needed
def test_python_scope_directives(tmp_path: Path) -> None:
    path = "app.py"
    source = """import state
def outer():
    state = None
    def use_global():
        global state; state.value = 1; state = None
    def use_nonlocal():
        nonlocal state; state.value = 2
def closure():
    import state
    def use_nonlocal():
        nonlocal state; state.value = 3; state = None
"""
    matches = _scan_source(tmp_path, path, source)
    assert write_sites(matches, (), ("state.py",)) == [
        WriteSite(path, 5, "attr", "state"),
        WriteSite(path, 11, "attr", "state"),
    ]


@ts_grammars
@pytest.mark.parametrize("comment", ["", "/* note */"])
def test_ts_type_only_imports(tmp_path: Path, suffix: str, comment: str) -> None:
    path = f"app.{suffix}"
    source = f"""import {comment} type {{ rm }} from 'node:fs';
import {{ type{comment} unlink as drop, type{comment} promises as fsp, writeFile as type }} from "fs";
import {comment} type * as state from "./state";
import {comment} type * as fs from "fs"; import type{comment} fsPromises from "node:fs/promises";
rm("wrong"); drop("wrong"); state.value = 1; type("real", "x");
fs.rmSync("wrong"); fsPromises.rm("wrong"); fsp.rm("wrong");
import {{ type{comment} appendFile }} from "fs"; appendFile("wrong");
"""
    matches = _scan_source(tmp_path, path, source)
    assert write_sites(matches, (), ("state.ts",)) == [WriteSite(path, 5, "fs", "real")]


@ts_grammars
@pytest.mark.parametrize(
    ("module", "call"), [("node:fs", "rmSync"), ("fs/promises", "rm")]
)
@pytest.mark.parametrize(
    ("clause", "runtime"),
    [
        ("fs", True),
        ("{ default as fs }", True),
        ("{ default /* note */ as fs }", True),
        ('{ "default" as fs }', True),
        ("type { default as fs }", False),
        ("{ type /* note */ default as fs }", False),
        ("{ type 'default' as fs }", False),
    ],
)
def test_ts_default_fs_imports(
    tmp_path: Path, suffix: str, module: str, call: str, clause: str, runtime: bool
) -> None:
    path = f"app.{suffix}"
    source = f'import {clause} from "{module}";\nfs.{call}("real");'
    matches = _scan_source(tmp_path, path, source)
    expected = [WriteSite(path, 2, "fs", "real")] if runtime else []
    assert write_sites(matches, (), ()) == expected


@ts_grammars
def test_node_fs_runtime_receivers(tmp_path: Path, suffix: str) -> None:
    imports = (
        'import fsp from "fs"; namespace N {import /* note */ fsp = Other.fs; fsp.rm("bad")}',
        r'import fsp from "node:f\s"; function f(){abstract class fsp {static rm() {}} fsp.rm("bad")}',
        r'import fsp from "node:fs\/promises"; namespace N {export namespace fsp {export function rm(){}} fsp.rm("bad")}',
        'import fsp from "fs"; namespace N {export namespace fsp.Inner {export const v=1} fsp.rm("bad")}',
        'import { "promises" as fsp } from "node:fs"',
        r'import { prom\u0069ses as fsp } from "node:fs"',
        r'import { "def\u0061ult" as fsp } from "node:fs/promises"',
        r'import fsp from "node:\u0066s/promises"',
        'import fsp = require("node:fs/promises")',
        'const fsp = require("node:fs/promises")',
        'const { promises: fsp } = require("fs")',
        'const fsp = require("fs").promises',
        'const require = mock; import fsp = require("fs")',
        'import type {require} from "other"; const fsp = require("fs")',
        'import fs from "fs"; const fsp = fs.promises',
        'const fsp = require("fs") as typeof import("fs")',
        'const fsp = (require(/* comment */ "fs"))',
        'let fsp; fsp = require("fs")',
        'const fsp = await import("node:fs/promises")',
        'import fs from "fs"; const fsp = opts.fs ?? wrap(fs)',
    )
    paths = [f"case{i:02}.{suffix}" for i in range(len(imports))]
    for path, declaration in zip(paths, imports, strict=True):
        (tmp_path / path).write_text(f'{declaration};\nfsp.rm("file");\n')
    for source in (
        'function f(){if(true){var fs=require("fs");}\nfs.rm("file");}',
        'import * as fs from "fs"; const { promises } = fs;\npromises.rm("file");',
    ):
        paths.append(f"case{len(paths)}.{suffix}")
        (tmp_path / paths[-1]).write_text(source)
    matches = _scan(tmp_path, paths)
    expected = [WriteSite(path, 2, "fs", "file") for path in paths]
    assert write_sites(matches, (), ()) == expected


@ts_grammars
def test_node_promise_methods(tmp_path: Path, suffix: str) -> None:
    path = f"app.{suffix}"
    source = """import fs from "node:fs";
fs.promises.rmSync("bad");
fs.promises.createWriteStream("bad");
fs.promises.rename("old", "new");
fs.createWriteStream("log");
fs.rmSync("cache");
import {rename as move} from "node:fs/promises";
move("old", "moved");
"""
    matches = _scan_source(tmp_path, path, source)
    assert write_sites(matches, (), ()) == [
        WriteSite(path, 4, "fs", "new"),
        WriteSite(path, 5, "fs", "log"),
        WriteSite(path, 6, "fs", "cache"),
        WriteSite(path, 8, "fs", "moved"),
    ]


@ts_grammars
@pytest.mark.parametrize("source", _sources("unrelated.txt"))
def test_invalid_node_receivers(tmp_path: Path, suffix: str, source: str) -> None:
    matches = _scan_source(tmp_path, f"app.{suffix}", source)
    assert not write_sites(matches, (), ())


@ts_grammars
def test_receivers_passed_as_arguments(tmp_path: Path, suffix: str) -> None:
    fs, rm = 'import fs from "fs"; ', 'fs.rmSync("x")'
    kept = (
        f"{fs}((fs) => {{ {rm}; }})(fs);",
        f"{fs}(function (fs) {{ {rm}; }})(fs);",
        f"{fs}(function (fs) {{ {rm}; }}(fs));",
        f"{fs}Promise.resolve(fs).then((fs) => {rm});",
        f"{fs}Promise.resolve(fs).then(fs => {rm});",
        f"{fs}((fs) => {{ ((fs) => {rm})(fs); }})(fs);",
        f"((fs) => {rm})(fs);",
        f'((fs) => {rm})(require("fs"));',
        f'import("node:fs").then((fs) => {rm});',
        f'const fs = require("fs").default; {rm};',
        f'const require = createRequire(u); const fs = require("fs"); {rm};',
        f"declare const fs: any; {rm};",
    )
    dropped = (
        f"{fs}function g() {{ const fs = local; ((fs) => {rm})(fs); }}",
        f"{fs}function g(fs: Disk) {{ Promise.resolve(fs).then((fs) => {rm}); }}",
        f"const fs = local; (function (fs) {{ {rm}; }})(fs);",
        f"{fs}const o = local; ((fs) => {{ const o = fs; {rm}; }})(o);",
    )
    paths = [f"case{i:02}.{suffix}" for i in range(len(kept + dropped))]
    sites = write_sites(_scan_each(tmp_path, paths, kept + dropped), (), ())
    assert sites == [WriteSite(path, 1, "fs", "x") for path in paths[: len(kept)]]


@ts_grammars
@pytest.mark.parametrize("source", _sources("writes.txt"))
def test_fs_writes_through_any_name(tmp_path: Path, suffix: str, source: str) -> None:
    matches = _scan_source(tmp_path, f"app.{suffix}", source)
    assert write_sites(matches, (), ()) == [WriteSite(f"app.{suffix}", 1, "fs", "x")]


@ts_grammars
def test_unreadable_fs_target(tmp_path: Path, suffix: str) -> None:
    source = 'import * as d from "fs"; d.rm(folder + "x");'
    matches = _scan_source(tmp_path, f"app.{suffix}", source)
    assert [s.target for s in write_sites(matches, (), ())] == [UNRESOLVED]


@ts_grammars
def test_match_order_does_not_change_sites(tmp_path: Path, suffix: str) -> None:
    source = """let fs, fsp;
function a() { fs = fsp; } function b() { fsp = fs; }
function c() { fsp = require("fs"); }
function use() { fs.rm("a"); fsp.rm("b"); }
"""
    matches = _scan_source(tmp_path, f"app.{suffix}", source)
    expected = write_sites(matches, (), ())
    for seed in range(50):
        shuffled = random.Random(seed).sample(matches, len(matches))
        assert write_sites(shuffled, (), ()) == expected


@ts_grammars
def test_repeated_destructures_check_require_once(tmp_path: Path, suffix: str) -> None:
    source = 'var { rm } = require("fs"); rm("a");\n' * 3
    matches = _scan_source(tmp_path, f"app.{suffix}", source)
    spy = patch.object(Lexical, "resolve_ts", autospec=True, side_effect=Lexical.resolve_ts)  # fmt: skip
    with spy as resolved:
        assert len(write_sites(matches, (), ())) == 3
    # Once for each of the three declarations, not again for each call.
    assert [c.args[2:] for c in resolved.call_args_list].count(("require", 1)) == 3


def test_lookups_do_not_walk_every_scope() -> None:
    """A walk of all 20,000 scopes for each of 20,000 calls takes over a minute."""

    def match(rule: str, at: int, size: int, **captures: str) -> Match:
        return Match(rule, "big.ts", 1, captures, byte_range=(at, at + size))

    matches: list[Match] = []
    for at in range(0, 2_000_000, 100):
        matches.append(match("write-scope-ts", at, 90, FUN="f"))
        matches.append(match("write-local-ts", at + 1, 1, OBJ="a"))
        matches.append(match("write-fs-ts", at + 10, 9, F="a.link", T="'x'"))
    started = time.perf_counter()
    assert write_sites(matches, (), ()) == []
    assert time.perf_counter() - started < 10


_RUST_FS_CASES: tuple[tuple[str, int], ...] = (
    # A local module or an import of one is not the standard library.
    ('mod fs { pub fn write(_: &str) {} }\nfn f() { fs::write("a"); }', 0),
    ('mod fs;\nfn f() { fs::write("a", "b"); }', 0),
    ('fn f() { fs::write("a", "b"); }\nmod fs;', 0),
    ('use crate::fs;\nfn f() { fs::write("a", "b"); }', 0),
    ('mod shim;\nuse shim::fs;\nfn f() { fs::write("a", "b"); }', 0),
    ('mod shim;\nuse shim as fs;\nfn f() { fs::write("a", "b"); }', 0),
    ('mod fs;\nmod t { use super::fs; fn f() { fs::write("a", "b"); } }', 0),
    ('fn f() { mod fs {} fs::write("a", "b"); }', 0),
    # Real filesystem writes.
    ('fn f() { fs::write("a", "b"); }', 1),
    ('use std::fs;\nfn f() { fs::write("a", "b"); }', 1),
    ('use std::{fs, io};\nfn f() { fs::write("a", "b"); }', 1),
    ('use tokio::fs;\nasync fn f() { fs::write("a", "b").await; }', 1),
    ('fn f() { std::fs::write("a", "b"); }', 1),
    ('async fn f() { tokio::fs::write("a", "b").await; }', 1),
    ('mod fs {}\nfn f() { std::fs::write("a", "b"); }', 1),
    ('mod fs {}\nfn f() { tokio::fs::write("a", "b"); }', 1),
    ('use fs_err as fs;\nfn f() { fs::write("a", "b"); }', 1),
    ('use std::fs;\nmod t { use super::fs; fn f() { fs::write("a", "b"); } }', 1),
    ('use std::fs;\nmod t { use super::*; fn f() { fs::write("a", "b"); } }', 1),
    # A sibling or inner module does not hide the outer import.
    ('use std::fs;\nmod t { mod fs {} }\nfn f() { fs::write("a", "b"); }', 1),
    ('mod fs {}\nmod t { use std::fs; fn f() { fs::write("a", "b"); } }', 1),
)


@ast_grep_needed
def test_rust_fs_resolves_by_declarations(tmp_path: Path) -> None:
    paths = [f"src/c{i}.rs" for i in range(len(_RUST_FS_CASES))]
    matches = _scan_each(tmp_path, paths, [source for source, _ in _RUST_FS_CASES])
    sites = write_sites(matches, SQL_CALLS, paths)
    counted = [sum(s.path == p and s.kind == "fs" for s in sites) for p in paths]
    assert counted == [expected for _, expected in _RUST_FS_CASES]
