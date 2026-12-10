"""The four charter rules an import edge must pass: ``may_import``, ``public``,
``layer`` and ``external``, and the message naming the module, its ``owns``
sentence and a fix hint.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.boundaries.charters import ASK_OVERSEER
from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.files import matches
from agent_practice_sprawl.lines import module_of

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from agent_practice_sprawl.config import Config, Module
    from agent_practice_sprawl.edgecheck.edges import Edge

type Reason = tuple[str, str]
"""Why an edge breaks the charter, and the fix hint; the hint may be empty."""


def owns(module: Module) -> str:
    return f'"{module.owns}"' if module.owns else "no owns sentence yet"


def _listed(names: Iterable[str]) -> str:
    return ", ".join(names) or "nothing"


def _may_import(importer: Module, target: Module) -> list[Reason]:
    allowed = importer.may_import
    if allowed is None or target.name in allowed:
        return []
    hint = f"import from {_listed(allowed)}" if allowed else "keep the code inside it"
    return [(f"{importer.name}'s may_import does not list {target.name}", hint)]


def _public(target: Module, edge: Edge) -> list[Reason]:
    public = target.public
    if public is None or matches(edge.dst, public):
        return []
    hint = f"use a public file of {target.name} ({_listed(public)})"
    return [(f"{edge.dst} is not a public file of {target.name}", hint)]


def _layer(cfg: Config, importer: Module, target: Module) -> list[Reason]:
    mine, theirs = importer.layer, target.layer
    if mine is None or theirs is None:
        return []
    if cfg.layers.index(theirs) >= cfg.layers.index(mine):
        return []
    hint = f"import from layer {mine} or a layer below it"
    return [(f"layer {mine} imports layer {theirs} above it", hint)]


def _external(importer: Module, edge: Edge) -> list[Reason]:
    allowed = importer.external
    if allowed is None or edge.dst in allowed:
        return []
    return [(f"its external lists {_listed(allowed)}", "")]


def _detail(
    importer: Module, target: Module | None, edge: Edge, why: list[Reason]
) -> str:
    where = f"{edge.src_file}:{edge.line}" if edge.line else edge.src_file
    what = (
        f"external package {edge.dst}"
        if target is None
        else f"{edge.dst} in {target.name} (owns {owns(target)})"
    )
    hints = [hint for _reason, hint in why if hint]
    fix = ", ".join([*hints, f"or {ASK_OVERSEER}"]) if hints else ASK_OVERSEER
    reasons = "; ".join(reason for reason, _hint in why)
    return f"{importer.name} (owns {owns(importer)}): {where} imports {what}, but {reasons}; {fix}"


def owner_of(cfg: Config) -> Callable[[str], str]:
    """``module_of`` that works out each path's module once."""
    seen: dict[str, str] = {}

    def owner(path: str) -> str:
        found = seen.get(path)
        if found is None:
            found = seen[path] = module_of(cfg, path)
        return found

    return owner


def judged(
    cfg: Config,
    modules: Mapping[str, Module],
    edge: Edge,
    owner: Callable[[str], str],
) -> tuple[Module, str] | None:
    """The importing module and the finding's detail, or None when the edge passes."""
    src = owner(edge.src_file)
    if src in CHARTERLESS_MODULES:
        return None
    importer = modules[src]
    if edge.external:
        why = _external(importer, edge)
        return (importer, _detail(importer, None, edge, why)) if why else None
    dst = owner(edge.dst)
    if dst in CHARTERLESS_MODULES or dst == src:
        return None
    target = modules[dst]
    why = [
        *_may_import(importer, target),
        *_public(target, edge),
        *_layer(cfg, importer, target),
    ]
    return (importer, _detail(importer, target, edge, why)) if why else None
