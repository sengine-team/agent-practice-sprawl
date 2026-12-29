"""Which crossings two charters allow, and how the baseline names the ones they do not."""

from __future__ import annotations

import json
from typing import Final

from agent_practice_sprawl.config.model import (
    BOUNDARY_EDGE_SECTIONS,
    CHARTERLESS_MODULES,
    Config,
    Module,
)

RESIDUAL_PREFIX: Final = "residual:"


def layer_allows(cfg: Config, importer: Module, target: Module) -> bool:
    """Whether an import stays in the same layer or goes down."""
    mine, theirs = importer.layer, target.layer
    return (
        mine is None
        or theirs is None
        or cfg.layers.index(theirs) >= cfg.layers.index(mine)
    )


def declares_public_import(cfg: Config, importer: Module, target: Module) -> bool:
    """Whether the two charters can exempt a crossing into a public file."""
    if importer.name == target.name or CHARTERLESS_MODULES & {
        importer.name,
        target.name,
    }:
        return False
    agreed = target.name in (importer.may_import or ()) and importer.name in (
        target.consumers or ()
    )
    return agreed and bool(target.public) and layer_allows(cfg, importer, target)


def residual_pair_id(source: str, target: str) -> str:
    """Encode a pair without the arrow every legacy aggregate ID contains."""
    pair = json.dumps((source, target)).replace(">", r"\u003e")
    return f"{RESIDUAL_PREFIX}{pair}"


def is_residual_pair(section: str, ident: str) -> bool:
    return (
        section in BOUNDARY_EDGE_SECTIONS
        and ident.startswith(RESIDUAL_PREFIX)
        and "->" not in ident
    )
