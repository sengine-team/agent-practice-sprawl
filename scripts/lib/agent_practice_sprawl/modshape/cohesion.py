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
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, cast

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.lines import is_test_module, module_of
from agent_practice_sprawl.modshape.startup import (
    has_own_code,
    script_files,
    started_by_name,
    used_imports,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.modshape.fan import Edge

type Pair = tuple[str, str]

MODULE_COHESION: Final = "module-cohesion"
COHESION_GROUPS: Final = "cohesion_groups"
_SURFACE_SUFFIXES: Final = frozenset({".h", ".hh", ".hpp", ".hxx"})


@dataclass(frozen=True)
class Cohesion:
    """Reported modules: their group counts and the files in each group."""

    counts: dict[str, int]
    groups: dict[str, list[list[str]]]


def repo_text(root: Path, path: str) -> str:
    """The text of a repo file, or nothing for a name that is not one."""
    file = root / path
    return file.read_text(encoding="utf-8", errors="replace") if file.is_file() else ""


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


def _uses(init: str, path: str, used: frozenset[str]) -> bool:
    """Whether the code of ``init`` reads something it imports from ``path``."""
    file = PurePosixPath(path)
    names = {file.parent.name if file.stem == "__init__" else file.stem}
    folder = PurePosixPath(init).parent
    if file.is_relative_to(folder):
        names.add(file.relative_to(folder).with_suffix("").parts[0])
    return "*" in used or bool(names & used)


def _init_links(own: set[Pair], read: Callable[[str], str]) -> set[Pair]:
    """Link the files on either side of an ``__init__.py`` that has its own code.

    One that no file of the module imports, or that only re-exports names, does
    not show that they belong together. Nor does a name that it only passes on:
    of the files it imports, only those its own code reads are joined.
    """
    links: set[Pair] = set()
    for init in {b for _, b in own if PurePosixPath(b).name == "__init__.py"}:
        if not has_own_code(text := read(init)):
            continue
        used = used_imports(text)
        linked = {a for a, b in own if b == init}
        linked |= {b for a, b in own if a == init and _uses(init, b, used)}
        around = sorted(path for path in linked if not _surface(path))
        links |= {(around[0], other) for other in around[1:]}
    return links


def _own_links(
    files: list[str], own: set[Pair], read: Callable[[str], str]
) -> set[Pair]:
    """Every link between ``files`` that the module makes itself."""
    known = set(files)
    links = {(min(p), max(p)) for p in own | _init_links(own, read) if set(p) <= known}
    return links | _header_links(files, own)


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
        if not (_surface(path) or name in CHARTERLESS_MODULES or is_test_module(name)):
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
        links = _own_links(paths, internal.get(name, set()), read)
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
