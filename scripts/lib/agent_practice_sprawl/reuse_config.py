"""Parse the ``[reuse]`` and ``[licenses]`` tables of ``agent-practice-sprawl.toml``.

``config.parse_config`` passes its ``ConfigError`` in as ``error``, so a bad
table is reported like any other config error without this module importing
``config``, which imports it. The reuse check reads the settings and the two
closed name lists, ``SHIPS`` and ``ECOSYSTEMS``, from here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.jsonshape import is_list, is_object

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

Ship = Literal["private", "permissive", "proprietary"]
SHIPS: Final[tuple[Ship, ...]] = ("private", "permissive", "proprietary")
ECOSYSTEMS: Final = ("python", "rust", "npm")

MIN_REASON_WORDS: Final = 5
DEFAULT_SHIP: Final = "private"


@dataclass(frozen=True)
class LicenseOverride:
    """One ``[licenses.overrides]`` entry: the SPDX id to use, and why."""

    license: str
    reason: str


@dataclass(frozen=True)
class LicensePolicy:
    """The ``[licenses]`` table."""

    ship: Ship
    overrides: Mapping[str, LicenseOverride]
    """Keyed by ``<ecosystem>:<package>``."""
    bundles: bool = False
    """The repo ships its whole environment, so transitive verdicts fail too."""


def _override(key: str, raw: object) -> LicenseOverride:
    where = f"[licenses.overrides] {key}"
    ecosystem, _, package = key.partition(":")
    if ecosystem not in ECOSYSTEMS or not package:
        raise ValueError(
            f"{where}: the key must be <ecosystem>:<package>, "
            f"the ecosystem one of {', '.join(ECOSYSTEMS)}"
        )
    if not is_object(raw) or set(raw) - {"license", "reason"}:
        raise ValueError(f"{where}: needs only license and reason")
    spdx, reason = raw.get("license"), raw.get("reason")
    if not isinstance(spdx, str) or not isinstance(reason, str):
        raise ValueError(f"{where}: license and reason must be strings")
    if len(reason.split()) < MIN_REASON_WORDS:
        raise ValueError(f"{where}: reason needs at least {MIN_REASON_WORDS} words")
    return LicenseOverride(spdx, reason)


def parse_policy(raw: object) -> LicensePolicy | None:
    """Read the ``[licenses]`` table; ``None`` when it is absent, so the check is off.

    Any ``[licenses]`` table, even an empty one, turns the check on; ``ship``
    defaults to ``private``. Raises ``ValueError`` for an unknown key, a ship
    outside ``SHIPS``, an override key that is not ``<ecosystem>:<package>`` or
    one with a reason under ``MIN_REASON_WORDS`` words.
    """
    if raw is None:
        return None
    if not is_object(raw):
        raise ValueError("[licenses] must be a table")
    if set(raw) - {"ship", "overrides", "bundles"}:
        raise ValueError(
            "[licenses]: unknown key; only ship, overrides and bundles are read"
        )
    bundles = raw.get("bundles", False)
    if not isinstance(bundles, bool):
        raise ValueError("[licenses]: bundles must be true or false")
    overrides = raw.get("overrides", {})
    if not is_object(overrides):
        raise ValueError("[licenses.overrides] must be a table")
    parsed = {key: _override(key, value) for key, value in overrides.items()}
    wanted = raw.get("ship", DEFAULT_SHIP)
    for ship in SHIPS:
        if ship == wanted:
            return LicensePolicy(ship, parsed, bundles)
    raise ValueError(f"[licenses]: ship must be one of {', '.join(SHIPS)}")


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
