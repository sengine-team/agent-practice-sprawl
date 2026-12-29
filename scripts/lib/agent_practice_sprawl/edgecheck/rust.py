"""Rust edges: module uses from cargo-modules, crate dependencies from cargo metadata.

cargo-modules has no JSON output, so ``parse_dot`` reads only the
``"a" -> "b"`` edge lines of ``cargo modules dependencies --no-externs``. It
runs without ``--acyclic``, so a cycle still prints its edges. ``owns``
edges are a module's own children, not imports, and are left out.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.edgecheck.cargo import crates
from agent_practice_sprawl.edgecheck.edges import Edge
from agent_practice_sprawl.readers.tool_result import ToolResult, parse_output
from agent_practice_sprawl.readers.tools import run_tool

if TYPE_CHECKING:
    from collections.abc import Sequence

CARGO_ENV: Final = "AGENT_PRACTICE_SPRAWL_CARGO"
CARGO_DEFAULT: Final = ("cargo",)
MODULES_ENV: Final = "AGENT_PRACTICE_SPRAWL_CARGO_MODULES"
MODULES_DEFAULT: Final = (
    "mise",
    "x",
    "cargo:cargo-modules@0.28",
    "--",
    "cargo",
    "modules",
)
TIMEOUT: Final = 60.0
DOT_EDGE: Final = re.compile(r'^\s*"([^"]+)"\s*->\s*"([^"]+)"(.*)$')
OWNS_LABEL: Final = 'label="owns"'
PATH_SEP: Final = "::"


def parse_dot(text: str) -> list[tuple[str, str]]:
    """Each ``uses`` edge of a cargo-modules DOT graph, as ``(from, to)`` paths."""
    pairs: list[tuple[str, str]] = []
    for line in text.splitlines():
        found = DOT_EDGE.match(line)
        if found is not None and OWNS_LABEL not in found.group(3):
            pairs.append((found.group(1), found.group(2)))
    return pairs


def _node_file(root: Path, crate_root: str, parts: list[str]) -> str:
    """The file defining the item at ``parts`` (after the crate name), else the crate root."""
    src = PurePosixPath(crate_root).parent
    while parts:
        base = src.joinpath(*parts)
        for candidate in (base.with_suffix(".rs"), base / "mod.rs"):
            if (root / candidate).is_file():
                return candidate.as_posix()
        parts.pop()
    return crate_root


def dot_edges(text: str, root: Path, crate_root: str, crate: str) -> list[Edge]:
    """File edges from one crate's DOT graph; ``crate_root`` is its ``lib.rs`` or ``main.rs``.

    A node outside ``crate``, such as a sysroot item or another crate's, gives no edge.
    """
    own = crate.replace("-", "_")
    edges: list[Edge] = []
    for src, dst in parse_dot(text):
        ends = [node.split(PATH_SEP) for node in (src, dst)]
        if any(parts[0] != own for parts in ends):
            continue
        pair = [_node_file(root, crate_root, parts[1:]) for parts in ends]
        if pair[0] != pair[1]:
            edges.append(Edge(pair[0], pair[1], "rust", 0))
    return list(dict.fromkeys(edges))


def rust_edges(root: Path, manifests: Sequence[str]) -> list[Edge] | ToolResult:
    """Crate and module edges of every crate under ``manifests``.

    ``AGENT_PRACTICE_SPRAWL_CARGO`` and ``AGENT_PRACTICE_SPRAWL_CARGO_MODULES`` replace the commands. A
    tool that is missing or fails gives a failed ``ToolResult``, never a pass.
    """
    edges: list[Edge] = []
    done: set[str] = set()
    for manifest in manifests:
        args = [
            "metadata",
            "--format-version",
            "1",
            "--no-deps",
            "--manifest-path",
            manifest,
        ]
        result = run_tool(CARGO_ENV, CARGO_DEFAULT, args, root, TIMEOUT)
        found = parse_output(
            result,
            lambda text: crates(text, root),
            "cargo metadata: unparseable output",
        )
        if isinstance(found, ToolResult):
            return found
        for crate in found:
            if crate.manifest in done:
                continue
            done.add(crate.manifest)
            args = ["dependencies", "--no-externs", "--no-sysroot"]
            args += ["--manifest-path", crate.manifest]
            args += ["--package", crate.name, *crate.target]
            dot = run_tool(MODULES_ENV, MODULES_DEFAULT, args, root, TIMEOUT)
            if not dot.ok:
                return dot
            edges += crate.edges
            edges += dot_edges(dot.stdout, root, crate.root_file, crate.crate_name)
    return list(dict.fromkeys(edges))
