"""Import edges between files, and the module edges they add up to."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.lines import is_declared_import, module_of

if TYPE_CHECKING:
    from collections.abc import Iterable

    from agent_practice_sprawl.config import Config
GRAPH_TIMEOUT: Final = 15
GRAPH_NOTES: Final = "graph-notes"
"""Extra key. Info notes about Python packages left out of the graph: a name
under more than one import root, a name the standard library uses, or a
``[graph] python_roots`` entry that holds no package."""
GRAPH_RULE: Final = 1
"""Version of the rule that decides which Python packages the graph reads.
Bump it whenever that rule changes, so ``seed_baseline`` re-seeds the
graph-derived sections of an older baseline instead of failing on every
import that became visible. 1: packages anywhere under the source globs."""
EDGE_SEP: Final = " : "
"""Separates an edge id's modules from the imported path."""
EDGE_ARROW: Final = " -> "
"""Separates an edge id's importer module from its imported module."""
EDGE_IMPORTERS: Final = "edge_importers"
"""Extra key. Each ``edges`` id with the files that import its path, so
``compare.follow_moves`` can trace an edge to its id before a move."""


@dataclass(frozen=True, order=True)
class FileEdge:
    """One file importing another. Both are repo-relative POSIX paths."""

    importer: str
    imported: str


class OutputError(ValueError):
    """A tool's JSON output does not have the expected shape."""


def keep(edges: Iterable[FileEdge], allowed: set[str]) -> list[FileEdge]:
    """Return the sorted unique edges whose two ends are both ``allowed``."""
    return sorted(
        {
            edge
            for edge in edges
            if edge.importer in allowed
            and edge.imported in allowed
            and edge.importer != edge.imported
        }
    )


def edge_id(source: str, target: str, imported: str) -> str:
    """``"<importer module> -> <imported module> : <imported path>"``."""
    return f"{source}{EDGE_ARROW}{target}{EDGE_SEP}{imported}"


def module_edges(
    edges: Iterable[FileEdge], cfg: Config, *, declared: set[str] | None = None
) -> dict[str, list[str]]:
    """Map each ratcheted crossing's id to its sorted importers.

    ``unassigned`` takes part; see ``edge_id`` for the id.
    """
    result: dict[str, set[str]] = {}
    modules = {module.name: module for module in cfg.modules}
    for edge in edges:
        source = module_of(cfg, edge.importer)
        target = module_of(cfg, edge.imported)
        if source == target:
            continue
        if is_declared_import(
            cfg, modules.get(source), modules.get(target), edge.imported
        ):
            if declared is not None:
                declared.add(edge_id(source, target, edge.imported))
            continue
        ident = edge_id(source, target, edge.imported)
        result.setdefault(ident, set()).add(edge.importer)
    return {ident: sorted(files) for ident, files in result.items()}


def _from_base(node: ast.ImportFrom, package: str) -> str | None:
    """The absolute module a ``from`` import reads from, or None when unknown."""
    if node.level == 0:
        return node.module
    parts = package.split(".") if package else []
    if node.level > len(parts):
        return None
    base = parts[: len(parts) - node.level + 1]
    return ".".join([*base, node.module] if node.module else base)


def imported_names(tree: ast.AST, package: str = "") -> set[str]:
    """Return the dotted names a parsed Python file imports.

    ``from a import b`` gives ``a`` and ``a.b``. Relative imports count only
    when ``package``, the dotted name of the file's own package, is given.
    """
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = _from_base(node, package)
            if base:
                names.add(base)
                names.update(f"{base}.{alias.name}" for alias in node.names)
    return names
