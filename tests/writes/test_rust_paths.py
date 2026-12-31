"""Rust paths: a file's module and target, and which ``fs::`` calls are file writes."""

from __future__ import annotations

import os
import shutil
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.readers.astgrep import ASTGREP_ENV, SGCONFIG, run_astgrep
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.writes.rust_paths import (
    rust_absolute,
    rust_crate,
    rust_module,
    rust_target,
)
from agent_practice_sprawl.writes.sites import write_sites

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

ast_grep_needed = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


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


_W = 'fn f() { fs::write("a", "b"); }\n'
_OWN = "pub fn write(_: &str, _: &str) {}\n"
_STD = "use std::fs;\n"
_GATED = "#[cfg(test)]\nmod fs;\n"

# Each tree has one ``fs::write`` call, which is a write unless ``fs`` is surely
# the repo's own module.
_OWN_FS: dict[str, Mapping[str, str]] = {
    "inline": {"src/lib.rs": "mod fs { pub fn write(_: &str, _: &str) {} }\n" + _W},
    "file": {"src/lib.rs": "mod fs;\n" + _W, "src/fs.rs": _OWN},
    "declared after": {"src/lib.rs": _W + "mod fs;\n", "src/fs.rs": _OWN},
    "folder": {"src/a.rs": "mod fs;\n" + _W, "src/a/fs/mod.rs": _OWN},
    "private use": {
        "src/lib.rs": "mod fs;\n" + _W,
        "src/fs.rs": "use std::path::Path;\n" + _OWN,
    },
    "in a block": {"src/lib.rs": 'fn f() { mod fs {} fs::write("a", "b"); }\n'},
    "in a module": {"src/lib.rs": "mod t { mod fs {} " + _W + "}\n"},
}

_WRITES: dict[str, Mapping[str, str]] = {
    "bare": {"src/lib.rs": _W},
    "std": {"src/lib.rs": _STD + _W},
    "std group": {"src/lib.rs": "use std::{fs, io};\n" + _W},
    "tokio": {"src/lib.rs": "use tokio::fs;\n" + _W},
    "fs_err": {"src/lib.rs": "use fs_err as fs;\n" + _W},
    "crate path": {"src/lib.rs": 'fn f() { std::fs::write("a", "b"); }\n'},
    "tokio path": {"src/lib.rs": 'fn f() { tokio::fs::write("a", "b"); }\n'},
    "rooted path": {
        "src/lib.rs": 'mod fs {}\nfn f() { ::std::fs::write("a", "b"); }\n'
    },
    "raw name": {"src/lib.rs": _STD + 'fn f() { r#fs::write("a", "b"); }\n'},
    "re-export": {
        "src/a.rs": "use crate::fs;\n" + _W,
        "src/lib.rs": "pub use std::fs;\n",
    },
    "nested re-export": {
        "src/a.rs": "use crate::sys::fs;\n" + _W,
        "src/sys.rs": "pub use std::fs;\n",
    },
    "parent import": {"src/a.rs": "use super::fs;\n" + _W, "src/lib.rs": _STD},
    "grandparent": {
        "src/lib.rs": _STD + "mod a { mod b { use super::super::fs; " + _W + "} }\n"
    },
    "inline crate use": {"src/lib.rs": _STD + "mod t { use crate::fs; " + _W + "}\n"},
    "parent mod": {"src/lib.rs": "mod fs {}\nmod t { use super::*; " + _W + "}\n"},
    "shim alias": {
        "src/a.rs": "use crate::shim as fs;\n" + _W,
        "src/shim.rs": "pub use fs_err::*;\n",
    },
    "gated mod and use": {
        "src/lib.rs": _GATED + "#[cfg(not(test))]\n" + _STD + _W,
        "src/fs.rs": _OWN,
    },
    "gated uses": {
        "src/lib.rs": "#[cfg(a)]\nuse std::fs;\n#[cfg(b)]\nuse crate::fs;\n" + _W
    },
    "gated uses reversed": {
        "src/lib.rs": "#[cfg(b)]\nuse crate::fs;\n#[cfg(a)]\nuse std::fs;\n" + _W
    },
    "gated mod and glob": {
        "src/lib.rs": _GATED + "use other::*;\n" + _W,
        "src/fs.rs": _OWN,
    },
    "gated mod": {"src/lib.rs": "#[cfg(unix)]\n// why\nmod fs {}\n" + _W},
    "moved mod": {"src/lib.rs": '#[path = "x.rs"]\nmod fs;\n' + _W, "src/fs.rs": _OWN},
    "gated body": {"src/lib.rs": "mod fs { #![cfg(unix)] }\n" + _W},
    "std glob": {"src/lib.rs": "mod fs { pub use std::fs::*; }\n" + _W},
    "std names": {"src/lib.rs": "mod fs { pub use std::fs::{write, read}; }\n" + _W},
    "file exports": {"src/lib.rs": "mod fs;\n" + _W, "src/fs.rs": "pub use real::*;\n"},
    "file imports": {"src/lib.rs": "mod fs;\n" + _W, "src/fs.rs": _STD + _OWN},
    "public use": {"src/lib.rs": "mod fs { pub(crate) use real::write; }\n" + _W},
    "macro beside": {"src/lib.rs": "mod fs {}\nshim!(fs);\n" + _W},
    "extern crate": {
        "src/lib.rs": "mod fs {}\nfn f() { extern crate fs_err as fs; "
        'fs::write("a", "b"); }\n'
    },
    "item macro": {"src/lib.rs": "mod fs { cfg_if! { pub use std::fs::*; } }\n" + _W},
    "item macro call": {"src/lib.rs": "mod fs { shim!(write); }\n" + _W},
    "file not found": {"src/lib.rs": "mod fs;\n" + _W},
    "two files": {
        "src/lib.rs": "mod fs;\n" + _W,
        "src/fs.rs": _OWN,
        "src/fs/mod.rs": _OWN,
    },
    "other module's mod": {"src/lib.rs": "mod t { mod fs {} }\n" + _W},
    "second binding": {"src/lib.rs": "mod fs {}\nmod t { use std::fs; }\n" + _W},
}


def _used(use: str) -> Mapping[str, str]:
    """An own ``mod fs``, and ``use`` inside the function that writes."""
    return {"src/lib.rs": f"mod fs {{}}\nfn f() {{ {use} {_W[9:]}"}


_WRITES |= {
    "glob": _used("use std::*;"),
    "other glob": _used("use other::*;"),
    "block comment": _used("use std::{ /* real */ fs };"),
    "line comment": _used("use std::{ // real\n fs };"),
    "raw import": _used("use std::r#fs;"),
    "raw alias": _used("use std::fs as r#fs;"),
}


def _fs_sites(root: Path, tree: Mapping[str, str]) -> int:
    for path, source in tree.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(source, encoding="utf-8")
    found = run_astgrep(root, list(tree), SGCONFIG)
    assert not isinstance(found, ToolResult), found
    return sum(s.kind == "fs" for s in write_sites(found, (), list(tree)))


@ast_grep_needed
@pytest.mark.parametrize(
    ("trees", "expected"), [(_OWN_FS, 0), (_WRITES, 1)], ids=["own", "writes"]
)
def test_rust_fs_is_left_out_only_when_surely_own(
    tmp_path: Path, trees: dict[str, Mapping[str, str]], expected: int
) -> None:
    counted = {
        name: _fs_sites(tmp_path / str(at), tree)
        for at, (name, tree) in enumerate(trees.items())
    }
    assert counted == dict.fromkeys(trees, expected)
