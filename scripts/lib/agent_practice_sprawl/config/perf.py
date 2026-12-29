"""Parse the ``[[perf]]`` tables of ``agent-practice-sprawl.toml``."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.config.values import (
    read_int,
    read_named,
    read_str,
    read_strs,
)
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from agent_practice_sprawl.config.values import Table

PerfKind = Literal["instructions", "count", "bytes", "wall"]

PERF_KINDS: Final[tuple[PerfKind, ...]] = ("instructions", "count", "bytes", "wall")
PERF_DEFAULT_TOLERANCE_PCT: Final = 2
"""Default ``tolerance_pct`` of an ``instructions`` budget; the others use 0."""


WALL_COUNTS: Final = {"runs": (2, 100), "warmup": (0, 10)}
"""The least and most of each hyperfine count a ``wall`` budget may set."""


@dataclass(frozen=True)
class PerfBudget:
    """One ``[[perf]]`` entry. ``command`` is an argv list; ``bytes`` uses ``paths``.

    ``runs`` of ``None`` leaves the count to hyperfine, which takes at least 10.
    """

    name: str
    kind: PerfKind
    command: tuple[str, ...]
    paths: tuple[str, ...]
    tolerance_pct: int
    reason: str
    runs: int | None = None
    warmup: int = 1


def _perf_kind(item: Table, where: str) -> PerfKind:
    kind = read_str(item, "kind", where)
    for known in PERF_KINDS:
        if kind == known:
            return known
    raise ConfigError(f"{where}: kind must be one of {', '.join(PERF_KINDS)}")


def _wall_count(item: Table, key: str, kind: PerfKind, where: str) -> int | None:
    if key not in item:
        return None
    if kind != "wall":
        raise ConfigError(f"{where}: only a wall budget takes {key}")
    low, high = WALL_COUNTS[key]
    count = read_int(item, key, where, low)
    if not low <= count <= high:
        raise ConfigError(f"{where}: {key} must be from {low} to {high}")
    return count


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
        runs = _wall_count(item, "runs", kind, where)
        warmup = _wall_count(item, "warmup", kind, where)
        result.append(
            PerfBudget(
                name,
                kind,
                command,
                paths,
                tolerance,
                reason,
                runs,
                1 if warmup is None else warmup,
            )
        )
    return tuple(result)
