"""Section ``module-cohesion``: whether a module's files belong together.

Files join when one imports the other, when both include a header of their
module, directly or through its other headers, or when one outside module
imports both. The value is the number of joined groups. Cohesion is distinct internal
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

type Pair = tuple[str, str]

SECTION: Final = "module-cohesion"
GROUPS_KEY: Final = "cohesion_groups"
_SURFACE_SUFFIXES: Final = frozenset({".h", ".hh", ".hpp", ".hxx"})


@dataclass(frozen=True)
class Cohesion:
    """Reported modules: their group counts and the files in each group."""

    counts: dict[str, int]
    groups: dict[str, list[list[str]]]


def _surface(path: str) -> bool:
    return PurePosixPath(path).name == "__init__.py" or _header(path)


def _header(path: str) -> bool:
    return PurePosixPath(path).suffix in _SURFACE_SUFFIXES


def _reached(path: str, headers: Mapping[str, list[str]]) -> list[str]:
    """Every header ``path`` includes, directly or through another header."""
    found = dict.fromkeys(headers.get(path, ()))
    todo = list(found)
    while todo:
        fresh = [h for h in headers.get(todo.pop(), ()) if h not in found]
        found.update(dict.fromkeys(fresh))
        todo += fresh
    return list(found)


def _header_links(files: list[str], includes: set[Pair]) -> set[Pair]:
    """Link the files that reach the same header through ``includes``."""
    headers: dict[str, list[str]] = {}
    for importer, imported in sorted(includes):
        if _header(imported):
            headers.setdefault(importer, []).append(imported)
    users: dict[str, str] = {}  # The first file that reaches each header.
    links: set[Pair] = set()
    for path in files:
        for header in _reached(path, headers):
            first = users.setdefault(header, path)
            if first != path:
                links.add((first, path))
    return links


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
) -> tuple[dict[str, set[Pair]], dict[str, list[Pair]]]:
    """Per module: its internal importer pairs, and pairs a consumer shares."""
    internal: dict[str, set[Pair]] = {}
    consumers: dict[tuple[str, str], list[str]] = {}
    for edge in edges:
        source = module_of(cfg, edge.importer)
        target = module_of(cfg, edge.imported)
        if edge.importer in tests or edge.importer == edge.imported:
            continue
        if source == target:
            internal.setdefault(source, set()).add((edge.importer, edge.imported))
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
        own = internal.get(name, set())
        links = {(min(p), max(p)) for p in own if set(p) <= known}
        links |= _header_links(paths, own)
        joined = _groups(
            paths, [*links, *(p for p in shared.get(name, []) if set(p) <= known)]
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
