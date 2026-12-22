"""What a Rust path names: files' modules and targets, and the repo's own modules."""

from __future__ import annotations

import posixpath
from dataclasses import replace
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.writes.lexical import MOD, USE

if TYPE_CHECKING:
    from collections.abc import Collection

    from agent_practice_sprawl.astgrep import Match
    from agent_practice_sprawl.writes.lexical import Lexical

_RUST_ROOTS: Final = frozenset({"lib", "main", "mod"})
# How many ``use`` items one lookup follows, which also ends a loop of them.
_MAX_HOPS: Final = 20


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


def is_local_module(lexical: Lexical, match: Match, name: str, depth: int = 0) -> bool:
    """True when a Rust path starting with ``name`` stays inside this crate.

    That is a ``mod`` item, or a ``use`` of one or of a ``crate``, ``self``
    or ``super`` path. An import from another crate is not.
    """
    # A path head is never a local variable, so look it up as a qualified name.
    head = replace(match, captures={"OBJ": name})
    binding = lexical.resolve(head, name) if depth < _MAX_HOPS else None
    span = match.byte_range
    if binding is None or span is None:
        return False
    kind, value, _ = binding
    if kind != USE:
        return kind == MOD
    root, *rest = value.split("::")
    around = lexical.scopes.around(span)  # A glob does not rename these roles.
    inline = next((s for s, role in around if role.startswith("module:")), None)
    if root == "super" and len(rest) == 1 and inline is not None:
        # Look the name up just outside the inline module, in this file.
        outside = replace(match, byte_range=(inline[0] - 1, inline[1]))
        return is_local_module(lexical, outside, rest[0], depth + 1)
    if root in {"crate", "self", "super"}:
        return True
    return root != name and is_local_module(lexical, match, root, depth + 1)


def is_own_fs(match: Match, lexical: Lexical) -> bool:
    """True when a Rust ``fs::`` call reaches the repo's own ``fs`` module."""
    callee = match.captures.get("F", "")
    return callee.startswith("fs::") and is_local_module(lexical, match, "fs")
