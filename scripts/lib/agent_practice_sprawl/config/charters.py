"""Read the ``[[module]]`` charters."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config.allowances import (
    parse_charter_exceptions,
    parse_cycles_allowed,
)
from agent_practice_sprawl.config.model import (
    APP_CONSUMER,
    CAPABILITIES,
    CHARTERLESS_MODULES,
    Module,
    Risk,
)
from agent_practice_sprawl.config.values import (
    Table,
    read_bool,
    read_choice,
    read_int,
    read_named,
    read_opt_limit,
    read_opt_strs,
    read_str,
    read_strs,
)
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from collections.abc import Sequence, Set
# Charter keys the boundary rules read (plan 12); a module setting none keeps today's behaviour.
BOUNDARY_KEYS: Final[tuple[str, ...]] = ("may_import", "public", "external", "layer", "exceptions")  # fmt: skip
CHARTER_KEYS: Final[tuple[str, ...]] = ("owns", "owns_writes", "capabilities", "consumers", "risk", "cycles_allowed", "max_fan_in", "max_fan_out", "entry", "parent", *BOUNDARY_KEYS)  # fmt: skip
# Write kinds an owns_writes entry may name; attr is implied, never written.
WRITE_KINDS: Final[tuple[str, ...]] = ("fs", "env", "sql")
ENV_CLAIM: Final = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\*?|\*")
SQL_CLAIM: Final = re.compile(r"[A-Za-z_][\w.]*")
RISKS: Final[tuple[Risk, ...]] = ("normal", "security")


def _risk(table: Table, where: str) -> Risk:
    return read_choice(table.get("risk", "normal"), RISKS, f"{where}: risk must be one of {', '.join(RISKS)}")  # fmt: skip


def _parent(table: Table, where: str) -> str | None:
    if "parent" not in table:
        return None
    value = table["parent"]
    if not isinstance(value, str):
        raise ConfigError(f"{where}: parent must be a string")
    return value


def _layer(table: Table, where: str, layers: Sequence[str]) -> str | None:
    if "layer" not in table:
        return None
    layer = read_str(table, "layer", where)
    if layer not in layers:
        known = ", ".join(layers) or "nothing; add [layers] order"
        raise ConfigError(
            f"{where}: unknown layer {layer!r}; [layers] order lists {known}"
        )
    return layer


def _module(name: str, item: Table, layers: Sequence[str]) -> Module:
    where = f"[[module]] {name}"
    if name in CHARTERLESS_MODULES and any(key in item for key in CHARTER_KEYS):
        raise ConfigError(f"{where}: the {name} module holds no single job, so it takes no charter ({', '.join(CHARTER_KEYS)})")  # fmt: skip
    if "budget_lines" not in item:
        raise ConfigError(f"{where}: missing required key budget_lines")
    owns = item.get("owns")
    if owns is not None and not isinstance(owns, str):
        raise ConfigError(f"{where}: owns must be a string")
    capabilities = read_opt_strs(item, "capabilities", where)
    for capability in capabilities or ():
        if capability not in CAPABILITIES:
            raise ConfigError(f"{where}: unknown capability {capability!r}; valid names are {', '.join(CAPABILITIES)}")  # fmt: skip
    owns_writes = read_strs(item, "owns_writes", where, ())
    for entry in owns_writes:
        parse_write_claim(entry, f"{where}: owns_writes")
    return Module(
        name=name, paths=read_strs(item, "paths", where, None),
        budget_lines=read_int(item, "budget_lines", where, 0), reason=read_str(item, "reason", where),
        owns=owns, owns_writes=owns_writes, capabilities=capabilities, consumers=read_opt_strs(item, "consumers", where),
        risk=_risk(item, where), tests=read_strs(item, "tests", where, ()),
        may_import=read_opt_strs(item, "may_import", where), public=read_opt_strs(item, "public", where),
        external=read_opt_strs(item, "external", where), layer=_layer(item, where, layers),
        parent=_parent(item, where),
        exceptions=parse_charter_exceptions(item, where), cycles_allowed=parse_cycles_allowed(item, where),
        max_fan_in=read_opt_limit(item, "max_fan_in", where), max_fan_out=read_opt_limit(item, "max_fan_out", where),
        entry=read_bool(item, "entry", where),
    )  # fmt: skip


def parse_write_claim(entry: str, where: str) -> None:
    """Reject an ``owns_writes`` or ``ignore_targets`` entry that is not a valid claim."""
    kind, sep, target = entry.partition(":")
    if kind not in WRITE_KINDS:
        raise ConfigError(f"{where} entry {entry!r} must start with one of {', '.join(WRITE_KINDS)}")  # fmt: skip
    if not sep:
        return
    path = PurePosixPath(target)
    valid = {
        "fs": bool(target.strip())
        and not path.is_absolute()
        and ".." not in path.parts,
        "env": ENV_CLAIM.fullmatch(target) is not None,
        "sql": SQL_CLAIM.fullmatch(target) is not None,
    }[kind]
    if not valid:
        raise ConfigError(f"{where} entry {entry!r} has no valid {kind} target")


def _unique_claims(modules: Sequence[Module]) -> None:
    owners: dict[str, list[str]] = {}
    for module in modules:
        for entry in dict.fromkeys(module.owns_writes):
            if ":" in entry:
                owners.setdefault(entry, []).append(module.name)
    for entry, names in owners.items():
        if len(names) > 1:
            raise ConfigError(f"owns_writes entry {entry!r} is claimed by more than one module: {', '.join(names)}")  # fmt: skip


def _check_references(module: Module, names: Set[str]) -> None:
    """Every module a charter names must be configured."""
    where = f"[[module]] {module.name}"
    for consumer in module.consumers or ():
        if consumer not in names | {APP_CONSUMER}:
            raise ConfigError(f"{where}: consumer {consumer!r} names no configured module (or {APP_CONSUMER})")  # fmt: skip
    for allowance in module.cycles_allowed:
        if allowance.module not in names - {module.name}:
            raise ConfigError(f"{where}: cycles_allowed module {allowance.module!r} names no other configured module")  # fmt: skip
    for target in module.may_import or ():
        if target not in names:
            raise ConfigError(f"{where}: may_import {target!r} names no configured module")  # fmt: skip


def parse_modules(raw: object, layers: Sequence[str]) -> tuple[Module, ...]:
    modules = [_module(name, item, layers) for name, item in read_named(raw, "module")]
    _unique_claims(modules)
    names = {module.name for module in modules}
    for module in modules:
        _check_references(module, names)
    return tuple(modules)
