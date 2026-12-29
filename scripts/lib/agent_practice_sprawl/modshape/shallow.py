"""Section ``module-shallow``: the deletion test for a charter module.

Three measures, each from data ``check`` already holds:

- depth: code lines over public symbols, below ``[modshape] min_depth``;
- forwarding: pass-through functions over all functions, at or above
  ``[modshape] max_forwarding``;
- single caller: exactly one importing module, with under
  ``[modshape] min_lines`` code lines.

A module fires when two of the three say shallow. Modules with no public
symbols, test modules, charterless modules and ``entry`` modules are skipped.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, NamedTuple, Protocol, cast

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.lines import is_test_module, module_of
from agent_practice_sprawl.modshape.fan import module_links

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

    from agent_practice_sprawl.config import Config, Modshape
    from agent_practice_sprawl.modshape.fan import Edge

MODULE_SHALLOW: Final = "module-shallow"
SHALLOW_REASONS: Final = "shallow_reasons"
_TO_FIRE: Final = 2


class Function(Protocol):
    """One measured function: its file and code lines."""

    @property
    def path(self) -> str: ...
    @property
    def nloc(self) -> int: ...


@dataclass(frozen=True)
class Scan:
    """Per-file inputs: measured functions, public symbols and pass-throughs."""

    funcs: Iterable[Function]
    public: Mapping[str, int]
    forwarding: Mapping[str, int]


@dataclass(frozen=True)
class Shallow:
    """Reported modules, valued 1, and the measures that fired for each."""

    counts: dict[str, int]
    reasons: dict[str, str]


def _per_module(
    cfg: Config, per_file: Mapping[str, int], tests: Collection[str]
) -> dict[str, int]:
    totals: dict[str, int] = {}
    for path, count in per_file.items():
        if path not in tests:
            name = module_of(cfg, path)
            totals[name] = totals.get(name, 0) + count
    return totals


class _Shape(NamedTuple):
    """One module's code lines, functions, pass-throughs, public symbols and callers."""

    lines: int
    functions: int
    forwards: int
    surface: int
    callers: list[str]


def _fired(shape: _Shape, limits: Modshape) -> list[str]:
    """The measures that call the module shallow."""
    lines, total, forward, surface, callers = shape
    fired: list[str] = []
    if (depth := lines / surface) < limits.min_depth:
        fired.append(f"depth {depth:.1f} < {limits.min_depth}")
    if total and forward / total >= limits.max_forwarding:
        fired.append(f"forwarding {forward}/{total} >= {limits.max_forwarding}")
    if len(callers) == 1 and lines < limits.min_lines:
        fired.append(f"single caller {callers[0]}, {lines} lines < {limits.min_lines}")
    return fired


def module_shallow(
    cfg: Config, scan: Scan, edges: Iterable[Edge], tests: Collection[str]
) -> Shallow:
    """Every module that two of the three shallow measures flag."""
    nloc: Counter[str] = Counter()
    count: Counter[str] = Counter()
    for f in scan.funcs:
        if f.path not in tests:
            name = module_of(cfg, f.path)
            nloc[name] += f.nloc
            count[name] += 1
    symbols = _per_module(cfg, scan.public, tests)
    forwards = _per_module(cfg, scan.forwarding, tests)
    importers, _ = module_links(cfg, edges, tests)
    counts: dict[str, int] = {}
    reasons: dict[str, str] = {}
    for module in cfg.modules:
        name = module.name
        surface = symbols.get(name, 0)
        if name in CHARTERLESS_MODULES or is_test_module(name) or module.entry or not surface:  # fmt: skip
            continue
        callers = sorted(importers.get(name, ()))
        shape = _Shape(nloc[name], count[name], forwards.get(name, 0), surface, callers)
        fired = _fired(shape, cfg.modshape)
        if len(fired) >= _TO_FIRE:
            counts[name] = 1
            reasons[name] = "; ".join(fired)
    return Shallow(counts, reasons)


def shallow_detail(
    section: str, ident: str, _value: int, was: str, extra: Mapping[str, object]
) -> str | None:
    """The finding detail for ``module-shallow``, else ``None``."""
    if section != MODULE_SHALLOW:
        return None
    found = extra.get(SHALLOW_REASONS)
    reason = cast("dict[str, object]", found).get(ident) if isinstance(found, dict) else None  # fmt: skip
    return f"shallow module (baseline {was}): {reason or '?'}; inline it into its caller or merge it with a neighbor"  # fmt: skip
