"""Read what a charter allows for a while: import exceptions and module cycles."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Final

from agent_practice_sprawl.config.model import (
    MIN_REASON_WORDS,
    CycleAllowance,
    Exception_,
)
from agent_practice_sprawl.config.values import (
    Table,
    check_keys,
    read_expires,
    read_str,
    read_table,
)
from agent_practice_sprawl.jsonshape import is_list
from agent_practice_sprawl.sidecar import ConfigError

CYCLE_ALLOWANCE_KEYS: Final = frozenset({"module", "reason"})
CHARTER_EXCEPTION_KEYS: Final = frozenset({"import", "reason", "expires", "from"})
CRATE_PATH: Final = re.compile(r"crate(::\w+)+")


def _import_target(target: str, where: str) -> str:
    path = PurePosixPath(target)
    if (
        not target or any(ch.isspace() for ch in target) or path.is_absolute()
        or ".." in path.parts or (":" in target and not CRATE_PATH.fullmatch(target))
    ):  # fmt: skip
        raise ConfigError(
            f"{where}: exceptions import {target!r} must be a dotted module, a repo-relative path, a crate:: path or a package name"
        )
    return target


def _charter_exception(raw: object, where: str) -> Exception_:
    item = read_table(raw, f"{where}: each exceptions entry")
    if unknown := sorted(set(item) - CHARTER_EXCEPTION_KEYS):
        raise ConfigError(f"{where}: unknown exceptions key {', '.join(unknown)}")
    target, reason = _import_target(read_str(item, "import", where), where), read_str(item, "reason", where)  # fmt: skip
    if len(reason.split()) < MIN_REASON_WORDS:
        raise ConfigError(f"{where}: the reason for exception {target} needs at least {MIN_REASON_WORDS} words")  # fmt: skip
    return Exception_(
        import_=target, reason=reason,
        expires=read_expires(item.get("expires"), f"{where}: exception {target}"),
        from_=read_str(item, "from", where) if "from" in item else None,
    )  # fmt: skip


def parse_charter_exceptions(table: Table, where: str) -> tuple[Exception_, ...]:
    raw = table.get("exceptions", [])
    if not is_list(raw):
        raise ConfigError(f"{where}: exceptions must be a list of inline tables")
    return tuple(_charter_exception(item, where) for item in raw)


def parse_cycles_allowed(table: Table, where: str) -> tuple[CycleAllowance, ...]:
    raw = table.get("cycles_allowed", [])
    if not is_list(raw):
        raise ConfigError(f"{where}: cycles_allowed must be a list of inline tables")
    result: list[CycleAllowance] = []
    for value in raw:
        item = read_table(value, f"{where}: each cycles_allowed entry")
        check_keys(item, CYCLE_ALLOWANCE_KEYS, f"{where}: cycles_allowed")
        other, reason = read_str(item, "module", where), read_str(item, "reason", where)
        if len(reason.split()) < MIN_REASON_WORDS:
            raise ConfigError(f"{where}: the reason for cycles_allowed {other} needs at least {MIN_REASON_WORDS} words")  # fmt: skip
        result.append(CycleAllowance(other, reason))
    return tuple(result)
