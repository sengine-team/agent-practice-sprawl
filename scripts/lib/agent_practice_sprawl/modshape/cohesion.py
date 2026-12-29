"""Section ``module-cohesion``: whether a module's files belong together.

Files join when one imports the other, when both include a header of their
module, directly or through its other headers, when both are linked to an
``__init__.py`` that has code of its own and that a file of the module imports,
or when one outside module
imports both. The value is the number of joined groups. Cohesion is distinct internal
edges over ``n - 1``, capped at 1. A module fires when its files
split into two or more groups, or when three or more files have cohesion below
``[modshape] min_cohesion``.
``__init__.py`` files and headers are the module's surface and are left out.
So is a file that no other file imports, that imports none of its module and
that is started by name (see ``modshape.startup``): the graph cannot say where it
belongs. A module with fewer than two other files is skipped.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, cast

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.lines import is_test_module, module_of
from agent_practice_sprawl.modshape.file_links import Pair, is_surface, own_links
from agent_practice_sprawl.modshape.startup import script_files, started_by_name

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.modshape.fan import Edge

MODULE_COHESION: Final = "module-cohesion"
COHESION_GROUPS: Final = "cohesion_groups"


@dataclass(frozen=True)
class Cohesion:
    """Reported modules: their group counts and the files in each group."""

    counts: dict[str, int]
    groups: dict[str, list[list[str]]]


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
    cfg: Config, edges: Iterable[Edge]
) -> tuple[dict[str, set[Pair]], dict[str, list[Pair]]]:
    """Per module: its internal importer pairs, and pairs a consumer shares."""
    internal: dict[str, set[Pair]] = {}
    consumers: dict[tuple[str, str], list[str]] = {}
    for edge in edges:
        source = module_of(cfg, edge.importer)
        target = module_of(cfg, edge.imported)
        if source == target:
            internal.setdefault(source, set()).add((edge.importer, edge.imported))
        else:
            consumers.setdefault((source, target), []).append(edge.imported)
    shared: dict[str, list[tuple[str, str]]] = {}
    for (_, target), used in consumers.items():
        shared.setdefault(target, []).extend((used[0], other) for other in used[1:])
    return internal, shared


def _members(cfg: Config, files: Iterable[str]) -> dict[str, list[str]]:
    """The files of each charter module that can split, without its surface."""
    members: dict[str, list[str]] = {}
    for path in sorted(files):
        name = module_of(cfg, path)
        if not (
            is_surface(path) or name in CHARTERLESS_MODULES or is_test_module(name)
        ):
            members.setdefault(name, []).append(path)
    return {name: paths for name, paths in members.items() if len(paths) > 1}


def _judged(
    files: Collection[str],
    edges: Iterable[Edge],
    internal: Mapping[str, set[Pair]],
    read: Callable[[str], str],
    roots: Sequence[str],
) -> list[str]:
    """``files`` without the unimported ones that are started by name."""
    placed = {e.imported for e in edges}
    placed.update(path for own in internal.values() for pair in own for path in pair)
    scripts = script_files(read("pyproject.toml"), roots)
    return [
        p
        for p in files
        if p in placed or not (p in scripts or started_by_name(p, read))
    ]


def module_cohesion(
    cfg: Config,
    files: Iterable[str],
    edges: Iterable[Edge],
    tests: Collection[str],
    read: Callable[[str], str] = lambda _: "",
) -> Cohesion:
    """Every module whose files split apart or link too thinly."""
    edges = [e for e in edges if e.importer not in tests and e.importer != e.imported]
    internal, shared = _links(cfg, edges)
    judged = _judged(set(files) - set(tests), edges, internal, read, cfg.python_roots)
    members = _members(cfg, judged)
    counts: dict[str, int] = {}
    groups: dict[str, list[list[str]]] = {}
    for name, paths in members.items():
        known = set(paths)
        links = own_links(paths, internal.get(name, set()), read)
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
    if section != MODULE_COHESION:
        return None
    found = extra.get(COHESION_GROUPS)
    listed = (
        cast("dict[str, object]", found).get(ident) if isinstance(found, dict) else None
    )
    if value == 1 and isinstance(listed, list):
        names = ", ".join(name for g in cast("list[list[str]]", listed) for name in g)
        return (
            f"1 file group (baseline {was}), but its files rarely import each other; "
            f"check that they share one job: {names}"
        )
    text = "; ".join(", ".join(cast("list[str]", g)) for g in cast("list[object]", listed)) if isinstance(listed, list) else "?"  # fmt: skip
    return f"{value} file groups (baseline {was}); split the charter along: {text}"
