"""Read one typed value from a TOML table, or raise ``ConfigError`` naming the key."""

from __future__ import annotations

import datetime
from typing import Final

from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.sidecar import ConfigError

ISO_DATE_LENGTH: Final = len("YYYY-MM-DD")


Table = dict[str, object]


def read_table(value: object, where: str) -> Table:
    if not is_object(value):
        raise ConfigError(f"{where} must be a table")
    return value


def read_tables(value: object, where: str) -> list[Table]:
    if not is_list(value):
        raise ConfigError(f"[[{where}]] must be an array of tables")
    return [read_table(item, where) for item in value]


def read_str(table: Table, key: str, where: str) -> str:
    value = table.get(key)
    if value is None:
        raise ConfigError(f"{where}: missing required key {key}")
    if not isinstance(value, str):
        raise ConfigError(f"{where}: {key} must be a string")
    return value


def read_int(table: Table, key: str, where: str, default: int) -> int:
    value = table.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{where}: {key} must be an integer")
    return value


def read_strs(
    table: Table, key: str, where: str, default: tuple[str, ...] | None
) -> tuple[str, ...]:
    value = table.get(key)
    if value is None:
        if default is None:
            raise ConfigError(f"{where}: missing required key {key}")
        return default
    if not is_list(value) or not all(isinstance(item, str) for item in value):
        raise ConfigError(f"{where}: {key} must be a list of strings")
    return tuple(str(item) for item in value)


def read_opt_strs(table: Table, key: str, where: str) -> tuple[str, ...] | None:
    if key not in table:
        return None
    return read_strs(table, key, where, None)


def read_choice[T](value: object, allowed: tuple[T, ...], message: str) -> T:
    for item in allowed:
        if value == item:
            return item
    raise ConfigError(f"{message}, got {value!r}")


def read_expires(value: object, where: str) -> datetime.date:
    problem = f"{where}: expires must be a YYYY-MM-DD date, got {value!r}"
    if isinstance(value, str) and len(value) == ISO_DATE_LENGTH:
        try:
            value = datetime.date.fromisoformat(value)
        except ValueError as error:
            raise ConfigError(problem) from error
    if not isinstance(value, datetime.date) or isinstance(value, datetime.datetime):
        raise ConfigError(problem)
    return value


def read_named(raw: object, kind: str) -> list[tuple[str, Table]]:
    """Return ``(name, table)`` for each ``[[kind]]`` entry; names must be unique."""
    result: list[tuple[str, Table]] = []
    seen: set[str] = set()
    for item in read_tables(raw, kind):
        name = read_str(item, "name", f"[[{kind}]]")
        if name in seen:
            raise ConfigError(f"duplicate {kind} name: {name}")
        seen.add(name)
        result.append((name, item))
    return result


def read_nonempty_strs(table: Table, key: str, where: str) -> tuple[str, ...]:
    values = read_strs(table, key, where, None)
    if not values:
        raise ConfigError(f"{where}: {key} must not be empty")
    return values


def read_opt_limit(table: Table, key: str, where: str) -> int | None:
    if key not in table:
        return None
    value = read_int(table, key, where, 0)
    if value < 0:
        raise ConfigError(f"{where}: {key} must not be negative")
    return value


def read_bool(table: Table, key: str, where: str) -> bool:
    value = table.get(key, False)
    if not isinstance(value, bool):
        raise ConfigError(f"{where}: {key} must be true or false")
    return value


def read_share(table: Table, key: str, where: str, default: float) -> float:
    value = table.get(key, default)
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not 0 <= value <= 1
    ):
        raise ConfigError(f"{where}: {key} must be a number from 0 to 1")
    return float(value)


def check_keys(table: Table, allowed: set[str] | frozenset[str], where: str) -> None:
    if unknown := sorted(set(table) - allowed):
        raise ConfigError(f"{where}: unknown key {', '.join(unknown)}")


def read_bound_int(
    table: Table, key: str, where: str, default: int, low: int = 0
) -> int:
    value = table.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < low:
        raise ConfigError(f"{where}: {key} must be a whole number, {low} or more")
    return value
