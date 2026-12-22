"""Section ``module-cohesion``: whether a module's files belong together.

Files join when one imports the other, or when one outside module imports
both. The value is the number of joined groups. Cohesion is distinct internal
edges over ``n - 1``, capped at 1. A module fires when its files
split into two or more groups, or when three or more files have cohesion below
``[modshape] min_cohesion``.
``__init__.py`` files and headers are the module's surface and are left out;
a module with fewer than two other files is skipped.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, cast

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.lines import is_test_module, module_of

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.modshape.fan import Edge

SECTION: Final = "module-cohesion"
GROUPS_KEY: Final = "cohesion_groups"
_SURFACE_SUFFIXES: Final = frozenset({".h", ".hh", ".hpp", ".hxx"})


@dataclass(frozen=True)
class Cohesion:
    """Reported modules: their group counts and the files in each group."""

    counts: dict[str, int]
    groups: dict[str, list[list[str]]]


def _surface(path: str) -> bool:
    name = PurePosixPath(path)
    return name.name == "__init__.py" or name.suffix in _SURFACE_SUFFIXES


def _groups(files: list[str], links: Iterable[tuple[str, str]]) -> list[list[str]]:
    parent = {f: f for f in files}

    def root(f: str) -> str:
        while parent[f] != f:
            parent[f] = parent[parent[f]]
            f = parent[f]
        return f

    for a, b in links:
        parent[root(a)] = root(b)
    joined: dict[str, list[str]] = {}
    for f in files:
        joined.setdefault(root(f), []).append(f)
    return sorted(joined.values())


def cohesion_value(files: int, internal: int) -> float:
    """Internal edges over ``files - 1``, capped at 1; 1 for one file."""
    return 1.0 if files < 2 else min(1.0, internal / (files - 1))


def _links(
    cfg: Config, edges: Iterable[Edge], tests: Collection[str]
) -> tuple[dict[str, set[tuple[str, str]]], dict[str, list[tuple[str, str]]]]:
    """Per module: its distinct internal file pairs, and pairs a consumer shares."""
    internal: dict[str, set[tuple[str, str]]] = {}
    consumers: dict[tuple[str, str], list[str]] = {}
    for edge in edges:
        source = module_of(cfg, edge.importer)
        target = module_of(cfg, edge.imported)
        if edge.importer in tests or edge.importer == edge.imported:
            continue
        if source == target:
            first, second = sorted((edge.importer, edge.imported))
            internal.setdefault(source, set()).add((first, second))
        else:
            consumers.setdefault((source, target), []).append(edge.imported)
    shared: dict[str, list[tuple[str, str]]] = {}
    for (_, target), used in consumers.items():
        shared.setdefault(target, []).extend((used[0], other) for other in used[1:])
    return internal, shared


def module_cohesion(
    cfg: Config, files: Iterable[str], edges: Iterable[Edge], tests: Collection[str]
) -> Cohesion:
    """Every module whose files split apart or link too thinly."""
    members: dict[str, list[str]] = {}
    for path in sorted(p for p in set(files) - set(tests) if not _surface(p)):
        members.setdefault(module_of(cfg, path), []).append(path)
    internal, shared = _links(cfg, edges, tests)
    counts: dict[str, int] = {}
    groups: dict[str, list[list[str]]] = {}
    for name, paths in members.items():
        if name in CHARTERLESS_MODULES or is_test_module(name) or len(paths) < 2:
            continue
        known = set(paths)
        links = [p for p in internal.get(name, set()) if set(p) <= known]
        joined = _groups(
            paths, links + [p for p in shared.get(name, []) if set(p) <= known]
        )
        value = cohesion_value(len(paths), len(links))
        if len(joined) >= 2 or (len(paths) >= 3 and value < cfg.modshape.min_cohesion):
            counts[name] = len(joined)
            groups[name] = joined
    return Cohesion(counts, groups)


def cohesion_detail(
    section: str, ident: str, value: int, was: str, extra: Mapping[str, object]
) -> str | None:
    """The finding detail for ``module-cohesion``, else ``None``."""
    if section != SECTION:
        return None
    found = extra.get(GROUPS_KEY)
    listed = (
        cast("dict[str, object]", found).get(ident) if isinstance(found, dict) else None
    )
    text = "; ".join(", ".join(cast("list[str]", g)) for g in cast("list[object]", listed)) if isinstance(listed, list) else "?"  # fmt: skip
    return f"{value} file groups (baseline {was}); split the charter along: {text}"
