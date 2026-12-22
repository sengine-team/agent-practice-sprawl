"""Parse the ``[[perf]]`` tables of ``agent-practice-sprawl.toml``."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.config import (
    ConfigError,
    read_int,
    read_named,
    read_str,
    read_strs,
)

if TYPE_CHECKING:
    from agent_practice_sprawl.config import Table

PerfKind = Literal["instructions", "count", "bytes", "wall"]

PERF_KINDS: Final[tuple[PerfKind, ...]] = ("instructions", "count", "bytes", "wall")
PERF_DEFAULT_TOLERANCE_PCT: Final = 2
"""Default ``tolerance_pct`` of an ``instructions`` budget; the others use 0."""


@dataclass(frozen=True)
class PerfBudget:
    """One ``[[perf]]`` entry. ``command`` is an argv list; ``bytes`` uses ``paths``."""

    name: str
    kind: PerfKind
    command: tuple[str, ...]
    paths: tuple[str, ...]
    tolerance_pct: int
    reason: str


def _perf_kind(item: Table, where: str) -> PerfKind:
    kind = read_str(item, "kind", where)
    for known in PERF_KINDS:
        if kind == known:
            return known
    raise ConfigError(f"{where}: kind must be one of {', '.join(PERF_KINDS)}")


def parse_perf(raw: object) -> tuple[PerfBudget, ...]:
    """Return the validated ``[[perf]]`` budgets."""
    result: list[PerfBudget] = []
    for name, item in read_named(raw, "perf"):
        where = f"[[perf]] {name}"
        kind = _perf_kind(item, where)
        command = read_strs(item, "command", where, ())
        paths = read_strs(item, "paths", where, ())
        if kind == "bytes" and (not paths or command):
            raise ConfigError(f"{where}: a bytes budget takes paths and no command")
        if kind != "bytes" and (not command or paths):
            raise ConfigError(f"{where}: a {kind} budget takes a command and no paths")
        default = PERF_DEFAULT_TOLERANCE_PCT if kind == "instructions" else 0
        tolerance = read_int(item, "tolerance_pct", where, default)
        if tolerance < 0:
            raise ConfigError(f"{where}: tolerance_pct must not be negative")
        reason = read_str(item, "reason", where)
        result.append(PerfBudget(name, kind, command, paths, tolerance, reason))
    return tuple(result)
