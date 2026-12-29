"""Sections ``module-fan-in`` and ``module-fan-out``: static module coupling.

Counts come from the import graph, in distinct charter modules, not files.
Test files are left out at both ends. ``unassigned`` counts as an end but is
never reported. A module that imports no other repo module is a stable base
and is skipped for fan-in. An ``entry`` module has no fan-out limit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.lines import is_test_module, module_of

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from agent_practice_sprawl.config import Config, Module

FAN_IN: Final = "module-fan-in"
FAN_OUT: Final = "module-fan-out"
MODSHAPE_NOTES: Final = "modshape_notes"
MAX_IN_KEY: Final = "max_module_fan_in"
MAX_OUT_KEY: Final = "max_module_fan_out"


class Edge(Protocol):
    """One file importing another, as the import graph gives it."""

    @property
    def importer(self) -> str: ...
    @property
    def imported(self) -> str: ...


@dataclass(frozen=True)
class Fan:
    """Over-limit counts per section, static hub notes and the highest counts.

    ``max_in`` and ``max_out`` cover every charter module, within its limit or not.
    """

    fan_in: dict[str, int]
    fan_out: dict[str, int]
    notes: tuple[str, ...]
    max_in: int = 0
    max_out: int = 0

    def extra(self) -> dict[str, object]:
        """The measurement extras: the highest counts, and any notes."""
        found: dict[str, object] = {MAX_IN_KEY: self.max_in, MAX_OUT_KEY: self.max_out}
        if self.notes:
            found[MODSHAPE_NOTES] = list(self.notes)
        return found


def module_links(
    cfg: Config, edges: Iterable[Edge], tests: Collection[str]
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """``(importers, imported)`` per module, over non-test module crossings."""
    importers: dict[str, set[str]] = {}
    imported: dict[str, set[str]] = {}
    for edge in edges:
        if edge.importer in tests or edge.imported in tests:
            continue
        source = module_of(cfg, edge.importer)
        target = module_of(cfg, edge.imported)
        if source == target or is_test_module(source) or is_test_module(target):
            continue
        importers.setdefault(target, set()).add(source)
        imported.setdefault(source, set()).add(target)
    return importers, imported


def _limits(cfg: Config, module: Module) -> tuple[int, int]:
    """The module's own fan-in and fan-out limits, else the repo's."""
    own_in, own_out = module.max_fan_in, module.max_fan_out
    return (
        cfg.modshape.max_fan_in if own_in is None else own_in,
        cfg.modshape.max_fan_out if own_out is None else own_out,
    )


def module_fan(cfg: Config, edges: Iterable[Edge], tests: Collection[str]) -> Fan:
    """Every module over its fan-in or fan-out limit, and every static hub."""
    importers, imported = module_links(cfg, edges, tests)
    fan_in: dict[str, int] = {}
    fan_out: dict[str, int] = {}
    notes: list[str] = []
    max_in = max_out = 0
    for module in cfg.modules:
        name = module.name
        if name in CHARTERLESS_MODULES or is_test_module(name):
            continue
        count_in = len(importers.get(name, ()))
        count_out = len(imported.get(name, ()))
        max_in, max_out = max(max_in, count_in), max(max_out, count_out)
        limit_in, limit_out = _limits(cfg, module)
        if count_out and count_in > limit_in:
            fan_in[name] = count_in
        if not module.entry and count_out > limit_out:
            fan_out[name] = count_out
        if count_in * 2 > limit_in and count_out * 2 > limit_out:
            notes.append(f"static hub {name}: fan-in {count_in} of {limit_in}, fan-out {count_out} of {limit_out}")  # fmt: skip
    return Fan(fan_in, fan_out, tuple(notes), max_in, max_out)


def fan_detail(
    section: str, ident: str, value: int, was: str, cfg: Config
) -> str | None:
    """The finding detail for the two fan sections, else ``None``."""
    module = next((m for m in cfg.modules if m.name == ident), None)
    if section == FAN_IN:
        limit = module.max_fan_in if module and module.max_fan_in is not None else cfg.modshape.max_fan_in  # fmt: skip
        return f"imported by {value} modules (baseline {was}, limit {limit}); split the module or route callers through a narrower one"  # fmt: skip
    if section == FAN_OUT:
        limit = module.max_fan_out if module and module.max_fan_out is not None else cfg.modshape.max_fan_out  # fmt: skip
        return f"imports {value} modules (baseline {was}, limit {limit}); move the work that needs them into fewer modules"  # fmt: skip
    return None
