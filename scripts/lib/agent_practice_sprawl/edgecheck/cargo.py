"""Crates and their dependencies, read from ``cargo metadata --format-version 1 --no-deps``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from agent_practice_sprawl.edgecheck.edges import Edge
from agent_practice_sprawl.jsonshape import is_list, is_object

if TYPE_CHECKING:
    from collections.abc import Sequence


class Crate(NamedTuple):
    """One package's root file, how cargo-modules selects it, and its dependency edges."""

    name: str
    manifest: str
    root_file: str
    target: tuple[str, ...]
    edges: list[Edge]
    crate_name: str


def _relative(root: Path, path: str) -> str | None:
    resolved = Path(path).resolve()
    base = root.resolve()
    return (
        resolved.relative_to(base).as_posix() if resolved.is_relative_to(base) else None
    )


def _dependency(root: Path, src: str, dep: object) -> Edge | None:
    """A normal dependency as an edge: a path crate's root file, else a package."""
    if not is_object(dep) or dep.get("kind") is not None:
        return None
    name, path = dep.get("name"), dep.get("path")
    if not isinstance(name, str):
        raise ValueError("dependency has no name")
    folder = _relative(root, path) if isinstance(path, str) else None
    if folder is None:
        return Edge(src, name, "rust", 0, external=True)
    lib = f"{folder}/src/lib.rs"
    return Edge(
        src, lib if (root / lib).is_file() else f"{folder}/Cargo.toml", "rust", 0
    )


def _root_target(
    root: Path, name: str, targets: Sequence[object]
) -> tuple[str, tuple[str, ...], str]:
    """The crate's root file (its lib, else its first target), the flags
    selecting it, and the target's crate name, which cargo-modules' paths start with."""
    libs = [t for t in targets if is_object(t) and "lib" in str(t.get("kind"))]
    first = (libs or targets)[0]
    src_path = first.get("src_path") if is_object(first) else None
    root_file = _relative(root, src_path) if isinstance(src_path, str) else None
    if root_file is None:
        raise ValueError("package root file is outside the repo")
    found = first.get("name") if is_object(first) else None
    target = found if isinstance(found, str) else name
    return root_file, ("--lib",) if libs else ("--bin", target), target


def _crate(root: Path, package: object) -> Crate:
    if not is_object(package):
        raise ValueError("package is not an object")
    name, manifest = package.get("name"), package.get("manifest_path")
    targets, deps = package.get("targets"), package.get("dependencies", [])
    if not isinstance(name, str) or not isinstance(manifest, str):
        raise ValueError("package has no name or manifest")
    if not is_list(targets) or not targets or not is_list(deps):
        raise ValueError("package has no targets")
    root_file, target, crate_name = _root_target(root, name, targets)
    edges = [e for d in deps if (e := _dependency(root, root_file, d)) is not None]
    return Crate(name, manifest, root_file, target, edges, crate_name)


def crates(text: str, root: Path) -> list[Crate]:
    """Read ``cargo metadata --format-version 1 --no-deps``. Raises ``ValueError``."""
    data: object = json.loads(text)
    packages = data.get("packages") if is_object(data) else None
    if not is_list(packages):
        raise ValueError("metadata has no packages list")
    return [_crate(root, package) for package in packages]


def crate_edges(text: str, root: Path) -> list[Edge]:
    """Each crate's normal dependencies, from ``cargo metadata``."""
    return [edge for crate in crates(text, root) for edge in crate.edges]
