"""Give each repo a name that stays the same from week to week."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path


@dataclass(frozen=True)
class RepoFolder:
    path: Path
    root_commit: str
    head: str
    committed_at: int
    origin: str | None
    """The name ``remote.origin.url`` gives, if any."""
    shallow: bool = False
    root_at: int = 0
    """Committer time of the root commit."""


def _shortest(names: Iterable[str]) -> str:
    return min(names, key=lambda name: (len(name), name))


def _claim_order(root: str, folders: list[RepoFolder]) -> tuple[bool, int, int, str]:
    """Sort key: the repo that keeps a clashing name sorts first."""
    full = any(not f.shallow for f in folders)
    return (not full, -len(folders), min(f.root_at for f in folders), root)


def stable_names(groups: dict[str, list[RepoFolder]]) -> dict[str, str]:
    """One unique name per root commit; see the module docstring."""
    base: dict[str, str] = {}
    for root, folders in groups.items():
        origins = [f.origin for f in folders if f.origin is not None]
        base[root] = _shortest(origins or [f.path.name for f in folders])
    named: dict[str, str] = {}
    for name in set(base.values()):
        claimants = sorted(
            (root for root in base if base[root] == name),
            key=lambda root: _claim_order(root, groups[root]),
        )
        named[claimants[0]] = name
        named.update({root: f"{name}-{root[:8]}" for root in claimants[1:]})
    clashes = Counter(named.values())
    return {
        root: name if clashes[name] == 1 else f"{base[root]}-{root}"
        for root, name in named.items()
    }
