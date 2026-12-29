"""Weakenings of what a module may import or expose."""

from __future__ import annotations

from itertools import takewhile
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from agent_practice_sprawl.config import declares_public_import, residual_pair_id
from agent_practice_sprawl.guardrails.charter_diff import Weakening
from agent_practice_sprawl.guardrails.coverage import GLOB_META, glob_covered_by

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agent_practice_sprawl.config import Config, Module


def uncovered(new: Sequence[str], old: Sequence[str]) -> list[str]:
    known = set(old)
    return sorted(
        glob
        for glob in new
        if glob not in known and not any(glob_covered_by(glob, prior) for prior in old)
    )


def _earlier_paths(cfg: Config) -> dict[str, tuple[str, ...]]:
    """Collect the patterns that can claim a path before each module does."""
    prior: list[str] = []
    paths: dict[str, tuple[str, ...]] = {}
    for module in cfg.modules:
        paths[module.name] = tuple(prior)
        prior.extend(module.paths)
    return paths


def _literal_prefix(glob: str) -> tuple[str, ...]:
    return tuple(
        takewhile(
            lambda part: not set(part).intersection(GLOB_META),
            PurePosixPath(glob).parts,
        )
    )


def _may_overlap(left: str, right: str) -> bool:
    first, second = _literal_prefix(left), _literal_prefix(right)
    shared = min(len(first), len(second))
    return first[:shared] == second[:shared]


def _lost_shadows(
    head: Config, cur: Config, modules: Mapping[str, Module]
) -> dict[str, list[str]]:
    before, after = _earlier_paths(head), _earlier_paths(cur)
    return {
        name: [
            glob
            for glob in uncovered(before.get(name, ()), after[name])
            if any(_may_overlap(glob, own) for own in mod.paths)
        ]
        for name, mod in modules.items()
        if before.get(name, ()) != after[name]
    }


def _permission_change(
    head: Config,
    before: tuple[Module | None, Module | None],
    after: tuple[Module, Module],
    unshadowed: Mapping[str, list[str]],
) -> tuple[str, str] | None:
    old_src, old_dst = before
    importer, target = after
    public = target.public or ()
    if (
        old_src is None
        or old_dst is None
        or not declares_public_import(head, old_src, old_dst)
    ):
        return (
            "ratcheted",
            f"exempt into {list(public)!r} from {list(importer.paths)!r} under {list(target.paths)!r}",
        )
    added = {
        "public globs": uncovered(public, old_dst.public or ()),
        "importer paths": uncovered(importer.paths, old_src.paths),
        "target paths": [
            path
            for path in uncovered(target.paths, old_dst.paths)
            if any(_may_overlap(path, glob) for glob in public)
        ],
        "unshadowed importer globs": unshadowed.get(importer.name, []),
        "unshadowed target globs": [
            path
            for path in unshadowed.get(target.name, [])
            if any(_may_overlap(path, glob) for glob in public)
        ],
    }
    if details := ", ".join(
        f"{kind} {paths!r}" for kind, paths in added.items() if paths
    ):
        return "previous exemption scope", details
    return None


def compare_import_permissions(head: Config, cur: Config, out: list[Weakening]) -> None:
    """Require a pair-scoped grant when a config edit can exempt more imports."""
    if head.modules == cur.modules and head.layers == cur.layers:
        return
    previous = {m.name: m for m in head.modules}
    current = {m.name: m for m in cur.modules}
    unshadowed = _lost_shadows(head, cur, current)
    for importer in cur.modules:
        for name in sorted(set(importer.may_import or ())):
            target = current[name]
            if not declares_public_import(cur, importer, target):
                continue
            identity = f"charter-import:{residual_pair_id(importer.name, target.name)}"
            before = previous.get(importer.name), previous.get(name)
            if change := _permission_change(
                head, before, (importer, target), unshadowed
            ):
                out.append(Weakening(identity, *change))
