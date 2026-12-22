"""The ``[licenses]`` table of ``agent-practice-sprawl.toml``: how the repo ships, and overrides.

``parse_policy`` reads it; ``settings`` calls it with the parsed TOML.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.reuse.license_table import SHIPS
from agent_practice_sprawl.reuse.manifests import ECOSYSTEMS

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agent_practice_sprawl.reuse.license_table import Ship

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
