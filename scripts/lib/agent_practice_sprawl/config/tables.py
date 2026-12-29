"""Read the tables that tune one check each, and the top-level lists."""

from __future__ import annotations

import datetime
from pathlib import PurePosixPath
from typing import Final

from agent_practice_sprawl.config.charters import parse_write_claim
from agent_practice_sprawl.config.model import (
    DEFAULT_PLAN_GLOBS,
    DEFAULT_PLAN_NEW_MODULES,
    DEFAULT_PRIVATE_NAMESPACES,
    DEFAULT_PRIVATE_PREFIXES,
    DEFAULT_RECONCILE_TOLERANCE,
    DEFAULT_RULE_DIRS,
    DEFAULT_SQL_CALLS,
    AdrTrace,
    Architecture,
    Boundary,
    Mode,
    Modshape,
    Privacy,
    Rejected,
    WriteSettings,
)
from agent_practice_sprawl.config.values import (
    Table,
    check_keys,
    read_bound_int,
    read_choice,
    read_named,
    read_opt_limit,
    read_share,
    read_str,
    read_strs,
    read_table,
)
from agent_practice_sprawl.sidecar import ConfigError

MODES: Final[tuple[Mode, ...]] = ("observe", "enforce")
PLANS_KEYS: Final[frozenset[str]] = frozenset(
    {"globs", "new_modules", "reconcile_tolerance"}
)
GRAPH_KEYS: Final = frozenset({"python_roots", "loose", "timeout_seconds", "cpp_include_dirs", "cpp_compile_commands"})  # fmt: skip
PRIVACY_KEYS: Final = frozenset({"private_prefixes", "private_namespaces"})
# subprocess can convert seconds to signed 32-bit milliseconds for poll().
MAX_GRAPH_TIMEOUT_SECONDS: Final = (2**31 - 1) // 1000
ARCHITECTURE_KEYS: Final[frozenset[str]] = frozenset({"seams", "literal_allowlist", "public_packages"})  # fmt: skip
WRITES_KEYS: Final = frozenset({"sql_calls", "ignore_targets"})
MODSHAPE_KEYS: Final = frozenset({"max_fan_in", "max_fan_out", "min_depth", "max_forwarding", "min_lines", "min_cohesion"})  # fmt: skip
ADR_TRACE_KEYS: Final = frozenset({"since", "rule_dirs"})
LAYERS_KEYS: Final = frozenset({"order"})


def parse_layers(raw: object) -> tuple[str, ...]:
    table = read_table(raw, "[layers]")
    if unknown := sorted(set(table) - LAYERS_KEYS):
        raise ConfigError(f"[layers]: unknown key {', '.join(unknown)}")
    order = read_strs(table, "order", "[layers]", ())
    if repeated := sorted({layer for layer in order if order.count(layer) > 1}):
        raise ConfigError(f"[layers]: order repeats {', '.join(map(repr, repeated))}")
    return order


def parse_base(growth: Table) -> str | None:
    value = growth.get("base")
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ConfigError("[growth]: base must be a non-empty string")
    return value


def parse_mode(growth: Table) -> Mode:
    return read_choice(growth.get("mode", "observe"), MODES, f"[growth]: mode must be one of {', '.join(MODES)}")  # fmt: skip


def parse_writes(raw: object) -> WriteSettings:
    where = "[writes]"
    table = read_table(raw, where)
    check_keys(table, WRITES_KEYS, where)
    ignore = read_strs(table, "ignore_targets", where, ())
    for entry in ignore:
        if not entry.startswith("fs:"):
            raise ConfigError(
                f"{where}: ignore_targets entry {entry!r} must be an fs: glob"
            )
        parse_write_claim(entry, f"{where}: ignore_targets")
    return WriteSettings(
        read_strs(table, "sql_calls", where, DEFAULT_SQL_CALLS), ignore
    )


def parse_adr_trace(raw: object) -> AdrTrace:
    where = "[adr_trace]"
    table = read_table(raw, where)
    check_keys(table, ADR_TRACE_KEYS, where)
    since = table.get("since")
    if since is not None and (not isinstance(since, datetime.date) or isinstance(since, datetime.datetime)):  # fmt: skip
        raise ConfigError(f"{where}: since must be a date, such as 2026-12-18")
    return AdrTrace(since, read_strs(table, "rule_dirs", where, DEFAULT_RULE_DIRS))


def parse_modshape(raw: object) -> Modshape:
    where, d = "[modshape]", Modshape()
    table = read_table(raw, where)
    check_keys(table, MODSHAPE_KEYS, where)
    ints = {key: read_opt_limit(table, key, where) for key in ("max_fan_in", "max_fan_out", "min_depth", "min_lines")}  # fmt: skip
    return Modshape(
        max_fan_in=d.max_fan_in if ints["max_fan_in"] is None else ints["max_fan_in"],
        max_fan_out=d.max_fan_out
        if ints["max_fan_out"] is None
        else ints["max_fan_out"],
        min_depth=d.min_depth if ints["min_depth"] is None else ints["min_depth"],
        max_forwarding=read_share(table, "max_forwarding", where, d.max_forwarding),
        min_lines=d.min_lines if ints["min_lines"] is None else ints["min_lines"],
        min_cohesion=read_share(table, "min_cohesion", where, d.min_cohesion),
    )


def parse_rejected(raw: object) -> tuple[Rejected, ...]:
    return tuple(
        Rejected(name, read_strs(item, "paths", f"[[rejected]] {name}", None), read_str(item, "decision", f"[[rejected]] {name}"))
        for name, item in read_named(raw, "rejected")
    )  # fmt: skip


def parse_boundaries(raw: object) -> tuple[Boundary, ...]:
    result: list[Boundary] = []
    for name, item in read_named(raw, "boundary"):
        where = f"[[boundary]] {name}"
        command = read_strs(item, "command", where, None)
        if not command:
            raise ConfigError(f"{where}: command must not be empty")
        result.append(Boundary(name, command))
    return tuple(result)


def parse_graph(raw: object) -> tuple[Table, int | None]:
    table = read_table(raw, "[graph]")
    check_keys(table, GRAPH_KEYS, "[graph]")
    if "timeout_seconds" not in table:
        return table, None
    timeout = read_bound_int(table, "timeout_seconds", "[graph]", 0, low=1)
    limit = MAX_GRAPH_TIMEOUT_SECONDS
    if timeout > limit:
        raise ConfigError(f"[graph]: timeout_seconds must be at most {limit}")
    return table, timeout


def parse_cpp_compile_commands(table: Table) -> str | None:
    value = table.get("cpp_compile_commands")
    if value is None:
        return None
    return read_str(table, "cpp_compile_commands", "[graph]")


def parse_privacy(raw: object) -> Privacy:
    table = read_table(raw, "[privacy]")
    check_keys(table, PRIVACY_KEYS, "[privacy]")
    return Privacy(
        private_prefixes=read_strs(
            table, "private_prefixes", "[privacy]", DEFAULT_PRIVATE_PREFIXES
        ),
        private_namespaces=read_strs(
            table, "private_namespaces", "[privacy]", DEFAULT_PRIVATE_NAMESPACES
        ),
    )


def parse_plans(raw: object) -> tuple[tuple[str, ...], int, float]:
    """The ``[plans]`` globs, new-modules limit and reconcile tolerance."""
    table = read_table(raw, "[plans]")
    check_keys(table, PLANS_KEYS, "[plans]")
    limit = read_bound_int(table, "new_modules", "[plans]", DEFAULT_PLAN_NEW_MODULES)
    tolerance = read_share(table, "reconcile_tolerance", "[plans]", DEFAULT_RECONCILE_TOLERANCE)  # fmt: skip
    return read_strs(table, "globs", "[plans]", DEFAULT_PLAN_GLOBS), limit, tolerance


def parse_architecture(raw: object) -> Architecture:
    where = "[architecture]"
    table = read_table(raw, where)
    check_keys(table, ARCHITECTURE_KEYS, where)
    return Architecture(
        seams=read_strs(table, "seams", where, ()),
        literal_allowlist=read_strs(table, "literal_allowlist", where, ()),
        public_packages=read_strs(table, "public_packages", where, ()),
    )


def parse_python_roots(table: Table) -> tuple[str, ...]:
    """Return ``[graph] python_roots`` as normalized repo-relative folders."""
    roots: list[str] = []
    for value in read_strs(table, "python_roots", "[graph]", ()):
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or not value.strip():
            raise ConfigError(f"[graph]: python_roots entry {value!r} must be a folder inside the repo, relative to its root")  # fmt: skip
        roots.append(path.as_posix())
    return tuple(dict.fromkeys(roots))
