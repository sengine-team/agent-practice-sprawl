"""Tests for the Rust edges: cargo-modules DOT and cargo metadata (plan 12)."""

from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path

import pytest
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.edgecheck.cargo import crate_edges
from agent_practice_sprawl.edgecheck.edges import Edge
from agent_practice_sprawl.edgecheck.findings import boundary_findings
from agent_practice_sprawl.edgecheck.rust import dot_edges, parse_dot, rust_edges
from agent_practice_sprawl.edgecheck.rustsource import code_only
from agent_practice_sprawl.readers.tool_result import ToolResult

DOT = Path(__file__).with_name("modules.dot")
"""Written in cargo-modules 0.28's ``dependencies`` DOT format, by hand:
cargo-modules is not installed where these tests run."""


def _touch(root: Path, *paths: str) -> None:
    for path in paths:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text("", encoding="utf-8")


def test_rust_dot_edges_parsed(tmp_path: Path) -> None:
    text = DOT.read_text(encoding="utf-8")
    assert parse_dot(text) == [
        ("demo::app", "demo::core::store::Store"),
        ("demo::app", "demo::core"),
        ("demo::app", "core::option::Option"),
        ("other_crate::Thing", "demo::core"),
        ("demo::core::store", "demo::core::store::Store"),
    ]
    src = "rs/demo/src"
    _touch(tmp_path, f"{src}/lib.rs", f"{src}/app.rs", f"{src}/core/mod.rs")
    _touch(tmp_path, f"{src}/core/store.rs")
    # The sysroot and other-crate edges give no edge.
    assert dot_edges(text, tmp_path, f"{src}/lib.rs", "demo") == [
        Edge(f"{src}/app.rs", f"{src}/core/store.rs", "rust", 0),
        Edge(f"{src}/app.rs", f"{src}/core/mod.rs", "rust", 0),
    ]


def _metadata(root: Path) -> str:
    def dep(name: str, path: str | None = None, kind: str | None = None) -> object:
        return {"name": name, "kind": kind, "path": path}

    app = {
        "name": "app",
        "manifest_path": str(root / "crates/app/Cargo.toml"),
        "targets": [{"kind": ["lib"], "src_path": str(root / "crates/app/src/lib.rs")}],
        "dependencies": [
            dep("store", str(root / "crates/store")),
            dep("util", str(root / "crates/util")),
            dep("serde"),
            dep("proptest", kind="dev"),
        ],
    }
    return json.dumps({"packages": [app]})


def test_rust_crate_dependency_outside_may_import_fails(tmp_path: Path) -> None:
    _touch(tmp_path, "crates/store/src/lib.rs", "crates/util/Cargo.toml")
    edges = crate_edges(_metadata(tmp_path), tmp_path)
    lib = "crates/app/src/lib.rs"
    assert edges == [
        Edge(lib, "crates/store/src/lib.rs", "rust", 0),
        Edge(lib, "crates/util/Cargo.toml", "rust", 0),
        Edge(lib, "serde", "rust", 0, external=True),
    ]
    cfg = parse_config(
        "[growth]\n"
        + "".join(
            f'[[module]]\nname = "{name}"\npaths = ["crates/{name}/**"]\n'
            f'budget_lines = 9\nreason = "r"\nowns = "The {name} job."\n{extra}'
            for name, extra in (
                ("app", 'may_import = ["util"]\nexternal = ["serde"]\n'),
                ("store", ""),
                ("util", ""),
            )
        )
    )
    [found] = boundary_findings(cfg, edges, date(2026, 11, 25))
    assert found.identity == f"{lib} -> crates/store/src/lib.rs"
    assert "import from util" in found.detail


def test_a_crate_dependency_belongs_to_the_files_that_use_it(tmp_path: Path) -> None:
    src = "crates/app/src"
    _touch(tmp_path, "crates/store/src/lib.rs", "crates/util/Cargo.toml")
    _touch(tmp_path, f"{src}/lib.rs", f"{src}/disk/mod.rs", f"{src}/wire.rs")
    (tmp_path / src / "lib.rs").write_text(
        "// store::open is called in disk.\npub mod disk;\nuse crate::disk::store::Row;\n"
    )
    (tmp_path / src / "disk/mod.rs").write_text("pub fn f() { ::store::open(); }\n")
    (tmp_path / src / "wire.rs").write_text("use store as s;\nuse serde::Serialize;\n")
    lib = "crates/store/src/lib.rs"
    assert crate_edges(_metadata(tmp_path), tmp_path) == [
        Edge(f"{src}/disk/mod.rs", lib, "rust", 0),
        Edge(f"{src}/wire.rs", lib, "rust", 0),
        # No file names util, so the crate's root file answers for it.
        Edge(f"{src}/lib.rs", "crates/util/Cargo.toml", "rust", 0),
        Edge(f"{src}/wire.rs", "serde", "rust", 0, external=True),
    ]


def test_a_renamed_dependency_is_found_by_its_local_name(tmp_path: Path) -> None:
    src = "crates/app/src"
    _touch(tmp_path, f"{src}/lib.rs", f"{src}/wire.rs")
    (tmp_path / src / "wire.rs").write_text("use json_lib::Value;\n")
    text = _metadata(tmp_path).replace(
        '"name": "serde",', '"name": "serde", "rename": "json-lib",'
    )
    assert Edge(f"{src}/wire.rs", "serde", "rust", 0, external=True) in crate_edges(
        text, tmp_path
    )


@pytest.mark.parametrize(
    "text",
    [
        'let u = "http://x"; serde::to();\n',
        'let q = \'"\'; serde::to(); let r = "";\n',
        "let q = '\\''; serde::to(); // x\n",
        "fn f<'a>(x: &'a str) { serde::to(x, \"\") }\n",
    ],
    ids=["slashes-in-string", "quote-char", "escaped-char", "lifetime"],
)
def test_a_use_after_a_literal_is_found(tmp_path: Path, text: str) -> None:
    assert _serde_users(tmp_path, text) == ["crates/app/src/wire.rs"]


@pytest.mark.parametrize(
    "text",
    [
        "/* serde::X */\n",
        "/* a /* b */ serde::X */\n",
        "/* open\n serde::X\n */\n",
        'let s = "serde::y";\n',
        'let s = "\\" serde::y";\n',
        'let s = r"serde::y";\n',
        'let s = r#"a " serde::y"#;\n',
        'let s = br##"a "# serde::y"##;\n',
        'let s = b"serde::y"; let c = c"serde::y";\n',
        '#[doc = "serde::y"]\nfn f() {}\n',
        '#[deprecated(note = "use serde::y instead")]\nfn f() {}\n',
        '// #[serde(with = "serde::x")]\n',
    ],
)
def test_a_name_in_a_comment_or_string_is_not_a_use(tmp_path: Path, text: str) -> None:
    assert _serde_users(tmp_path, text) == ["crates/app/src/lib.rs"]


@pytest.mark.parametrize(
    "key",
    [
        "with",
        "serialize_with",
        "deserialize_with",
        "default",
        "skip_serializing_if",
        "crate",
        "remote",
        "getter",
        "from",
        "try_from",
        "into",
    ],
)
def test_a_serde_path_key_is_a_use(tmp_path: Path, key: str) -> None:
    text = f'struct A {{ #[serde(rename = "b", {key} = "serde::x")] a: u8 }}\n'
    assert _serde_users(tmp_path, text) == ["crates/app/src/wire.rs"]


@pytest.mark.parametrize(
    "attribute",
    [
        '#[schemars(schema_with = "serde::x")]',
        '#[schemars(with = "::serde::x::Y")]',
        '#[cfg_attr(feature = "s", serde(with = "serde::x"))]',
        '#[cfg_attr(all(unix, a), derive(B), serde(default = "serde::x"))]',
        '#[serde(\n    // why\n    with = "serde::x"\n)]',
        '#[serde(with = /* why */ "serde::x")]',
        '#[serde(with = // why\n    "serde::x")]',
    ],
)
def test_a_path_attribute_form_is_a_use(tmp_path: Path, attribute: str) -> None:
    assert _serde_users(tmp_path, f"{attribute}\nstruct A;\n") == [
        "crates/app/src/wire.rs"
    ]


@pytest.mark.parametrize(
    "text",
    [
        '#[serde(rename = "serde::entry")]',
        '#[instrument(target = "serde::client")]',
        '#[should_panic(expected = "serde::x")]',
        '#[expect(dead_code, reason = "serde::y")]',
        '#[cfg_attr(docsrs, doc = "serde::y")]',
        '#[other(with = "serde::y")]',
        '#[serde(bound(serialize = "serde::y"))]',
        '#[serde(default)]\nconst default: &str = "serde::y";',
        '// #[serde(\nlet default = "serde::y";',
    ],
)
def test_an_ordinary_attribute_string_is_not_a_use(tmp_path: Path, text: str) -> None:
    assert _serde_users(tmp_path, f"{text}\nfn f() {{}}\n") == ["crates/app/src/lib.rs"]


def test_one_huge_attribute_is_read_in_linear_time() -> None:
    keys = 3000
    text = f"#[serde({'with = "a::b", ' * keys})]\nstruct A;\n"
    started = time.process_time()
    assert code_only(text).count("a::b") == keys
    # Linear work takes milliseconds; rereading the attribute per key takes minutes.
    assert time.process_time() - started < 10


def _serde_users(root: Path, text: str) -> list[str]:
    src = "crates/app/src"
    _touch(root, f"{src}/lib.rs", f"{src}/wire.rs")
    (root / src / "wire.rs").write_text(text, encoding="utf-8")
    edges = crate_edges(_metadata(root), root)
    return [e.src_file for e in edges if e.dst == "serde"]


@pytest.mark.parametrize("folder", ["app", "."], ids=["crate-root", "repo-root"])
def test_a_crate_rooted_at_its_folder_reads_only_its_own_files(
    tmp_path: Path, folder: str
) -> None:
    base = tmp_path / folder
    own = ["lib.rs", "wire.rs"]
    other = ["tests/it.rs", "benches/b.rs", "examples/e.rs", ".cache/c.rs", "sub/x.rs"]
    _touch(base, *own, *other, "Cargo.toml", "sub/Cargo.toml")
    for path in [*own[1:], *other]:
        (base / path).write_text("use serde::Serialize;\n", encoding="utf-8")
    package = {
        "name": "app",
        "manifest_path": str(base / "Cargo.toml"),
        "targets": [{"kind": ["lib"], "src_path": str(base / "lib.rs")}],
        "dependencies": [{"name": "serde", "kind": None, "path": None}],
    }
    edges = crate_edges(json.dumps({"packages": [package]}), tmp_path)
    assert [e.src_file for e in edges] == [
        (base / "wire.rs").relative_to(tmp_path).as_posix()
    ]


def test_a_module_named_tests_below_src_is_read(tmp_path: Path) -> None:
    src = "crates/app/src"
    _touch(tmp_path, f"{src}/lib.rs", f"{src}/tests/mod.rs", "crates/app/Cargo.toml")
    (tmp_path / src / "tests/mod.rs").write_text("use serde::X;\n", encoding="utf-8")
    edges = crate_edges(_metadata(tmp_path), tmp_path)
    assert Edge(f"{src}/tests/mod.rs", "serde", "rust", 0, external=True) in edges


def test_rust_edges_without_crates_runs_nothing(tmp_path: Path) -> None:
    assert rust_edges(tmp_path, []) == []


def test_rust_edges_missing_tool_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _touch(tmp_path, "Cargo.toml")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_CARGO", "/nonexistent/cargo")
    found = rust_edges(tmp_path, ["Cargo.toml"])
    assert isinstance(found, ToolResult)
    assert not found.ok


def test_cargo_modules_runs_without_sysroot_once_per_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A workspace manifest and a member list the same crate: cargo-modules runs once."""
    _touch(tmp_path, "Cargo.toml", "crates/app/Cargo.toml", "crates/app/src/main.rs")
    app = str(tmp_path / "crates/app")
    main = {"kind": ["bin"], "name": "app-cli", "src_path": f"{app}/src/main.rs"}
    package = {"name": "app", "manifest_path": f"{app}/Cargo.toml", "targets": [main]}
    (tmp_path / "meta.json").write_text(json.dumps({"packages": [package]}))
    log = tmp_path / "args.log"
    meta = (tmp_path / "meta.json").as_posix()
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_CARGO", f"sh -c 'cat \"{meta}\"' x")
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_CARGO_MODULES",
        f'sh -c \'printf "%s\\n" "$*" >> "{log.as_posix()}"\' x',
    )
    assert rust_edges(tmp_path, ["Cargo.toml", "crates/app/Cargo.toml"]) == []
    [line] = log.read_text(encoding="utf-8").splitlines()
    assert "--no-sysroot" in line.split()
    assert line.endswith("--bin app-cli")
