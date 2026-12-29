"""Where source starts inside each of those folders."""

from __future__ import annotations

from itertools import product
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from agent_practice_sprawl.init.path_scope import PathScope, PathsError, is_under

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping


def _roots_by_prefix(scope: PathScope, files: Iterable[str]) -> dict[str, set[str]]:
    """Map each prefix to the folders it matches that hold one of ``files``."""
    found: dict[str, set[str]] = {prefix: set() for prefix in scope.prefixes}
    for path in files:
        parts = PurePosixPath(path).parts
        for prefix in scope.prefixes:
            depth = len(PurePosixPath(prefix).parts)
            folder = PurePosixPath(*parts[:depth])
            if len(parts) > depth and folder.full_match(prefix):
                found[prefix].add(folder.as_posix())
    return found


def _uncovered(scope: PathScope, roots: Mapping[str, set[str]]) -> Iterator[str]:
    """The prefixes with a folder no other prefix has, or given before their equal."""
    for index, prefix in enumerate(scope.prefixes):
        mine = roots[prefix]
        covered = any(
            other != prefix
            and mine <= roots[other]
            and (mine != roots[other] or scope.prefixes.index(other) < index)
            for other in scope.prefixes
        )
        if not covered:
            yield prefix


def resolve_roots(scope: PathScope, files: Iterable[str]) -> PathScope:
    """Drop prefixes whose folders another prefix already covers.

    ``plugins/a`` is dropped next to ``plugins/*``; of two prefixes with the
    same folders, the first given stays. Raises PathsError when a folder of
    one prefix holds a folder of another, such as ``plugins`` and
    ``plugins/a``, naming both.
    """
    roots = _roots_by_prefix(scope, files)
    kept = tuple(_uncovered(scope, roots))
    for outer_prefix, inner_prefix in product(kept, kept):
        for outer, inner in product(roots[outer_prefix], roots[inner_prefix]):
            if is_under(inner, outer):
                raise PathsError(
                    f"--paths {outer_prefix}/** and {inner_prefix}/** "
                    f"overlap: folder {outer} holds {inner}; give only one"
                )
    return PathScope(kept)
