"""The ``[reuse]`` and ``[licenses]`` tables of ``agent-practice-sprawl.toml``.

``config.parse_config`` passes its ``ConfigError`` in as ``error``, so a bad
table is reported like any other config error without this module importing
``config``, which imports it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.reuse.license_policy import parse_policy

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from agent_practice_sprawl.reuse.license_policy import LicensePolicy

REUSE_TABLES: Final = frozenset({"reuse", "licenses"})
"""The top-level tables this module reads."""
REUSE_KEYS: Final = ("utilities", "own_copyright", "frameworks", "timeout_seconds")
MAX_REUSE_TIMEOUT_SECONDS: Final = (2**31 - 1) // 1000


@dataclass(frozen=True)
class ReuseSettings:
    """What the ``[reuse]`` and ``[licenses]`` tables set."""

    utilities: tuple[str, ...] = ()
    """``[reuse] utilities``: globs or folders where hand-written helpers are fine."""
    own_copyright: tuple[str, ...] = ()
    """``[reuse] own_copyright``: holders whose copyright lines are not third-party."""
    frameworks: tuple[str, ...] = ()
    """``[reuse] frameworks``: more large frameworks never proposed for vendoring."""
    timeout_seconds: int | None = None
    """``[reuse] timeout_seconds``: the reuse source's whole deadline; ``None`` keeps the shared one."""
    licenses: LicensePolicy | None = None
    """The ``[licenses]`` table; ``None`` when absent, so no license check runs.

    An empty table turns the check on with ``ship = "private"``."""


def _strs(table: Mapping[str, object], key: str) -> tuple[str, ...]:
    value = table.get(key, [])
    if not is_list(value) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"[reuse]: {key} must be a list of strings")
    return tuple(str(item) for item in value)


def _timeout(table: Mapping[str, object]) -> int | None:
    value = table.get("timeout_seconds")
    if value is None:
        return None
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= MAX_REUSE_TIMEOUT_SECONDS
    ):
        raise ValueError(
            f"[reuse]: timeout_seconds must be a whole number from 1 to {MAX_REUSE_TIMEOUT_SECONDS}"
        )
    return value


def _settings(data: Mapping[str, object]) -> ReuseSettings:
    reuse = data.get("reuse", {})
    if not is_object(reuse):
        raise ValueError("[reuse] must be a table")
    if set(reuse) - set(REUSE_KEYS):
        raise ValueError(f"[reuse]: unknown key; only {', '.join(REUSE_KEYS)} are read")
    return ReuseSettings(
        utilities=_strs(reuse, "utilities"),
        own_copyright=_strs(reuse, "own_copyright"),
        frameworks=_strs(reuse, "frameworks"),
        timeout_seconds=_timeout(reuse),
        licenses=parse_policy(data.get("licenses")),
    )


def parse_settings(
    data: Mapping[str, object], error: Callable[[str], Exception]
) -> ReuseSettings:
    """Read both tables from the parsed ``agent-practice-sprawl.toml``; raise ``error`` when one is invalid."""
    try:
        return _settings(data)
    except ValueError as problem:
        raise error(str(problem)) from problem
