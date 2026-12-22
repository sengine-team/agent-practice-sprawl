"""What a Rust path names: a file's module and Cargo target."""

from __future__ import annotations

import posixpath
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Collection

_RUST_ROOTS: Final = frozenset({"lib", "main", "mod"})


def rust_module(path: str) -> list[str]:
    """The module a Rust file is, from its path under the last ``src``."""
    parts = path.removesuffix(".rs").split("/")
    if "src" in parts:
        parts = parts[len(parts) - parts[::-1].index("src") :]
    if len(parts) >= 2 and parts[0] == "bin":
        parts = parts[2:]
    if parts and parts[-1] in _RUST_ROOTS:
        parts = parts[:-1]
    return ["crate", *parts]


def rust_crate(path: str, files: Collection[str]) -> str:
    """Prefer the nearest Cargo.toml, then the parent of the last src directory."""
    folder = posixpath.dirname(path)
    while folder:
        if posixpath.join(folder, "Cargo.toml") in files:
            return folder
        folder = posixpath.dirname(folder)
    if "Cargo.toml" in files:
        return ""
    return path.rpartition("/src/")[0]


def rust_target(path: str, files: Collection[str]) -> str:
    """Distinguish library statics from main, build, binary and auxiliary targets."""
    package = rust_crate(path, files)
    prefix = f"{package}/" if package else ""
    rel = path.removeprefix(prefix)
    parts = rel.split("/")
    if parts[:2] == ["src", "bin"] and len(parts) >= 3:
        return f"{package}:bin:{parts[2].removesuffix('.rs')}"
    if rel == "build.rs":
        return f"{package}:build"
    if parts[0] in {"examples", "tests", "benches"} and len(parts) >= 2:
        kind = {"examples": "example", "tests": "test", "benches": "bench"}[parts[0]]
        return f"{package}:{kind}:{parts[1].removesuffix('.rs')}"
    lib = f"{prefix}src/lib.rs" in files
    main = f"{prefix}src/main.rs" in files
    if rel == "src/main.rs" or (not lib and main and parts[:1] == ["src"]):
        return f"{package}:bin:main"
    return f"{package}:lib"


def rust_absolute(segments: list[str], here: list[str]) -> list[str]:
    """Resolve a leading ``self`` or ``super`` against this file's module."""
    if segments[:1] == ["self"]:
        return here + segments[1:]
    if segments[:1] != ["super"]:
        return segments
    base = here
    while segments[:1] == ["super"]:
        base, segments = base[:-1] or base, segments[1:]
    return base + segments
