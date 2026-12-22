"""``rules/licenses.toml``: each license family's verdict for each way of shipping.

The table maps SPDX ids to families, gives every family or id a rule per ship
(``private``, ``permissive``, ``proprietary``), lists the ``WITH`` exceptions
that relax a license, the aliases tools print for SPDX ids, and the qualifier
classifiers (``OSI Approved``) that name no license.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.root import TOOL_ROOT

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

Verdict = Literal[
    "allow", "vendor-with-notice", "dynamic-link-only", "clean-room", "avoid"
]
RULES_PATH: Final = TOOL_ROOT / "rules" / "licenses.toml"
Ship = Literal["private", "permissive", "proprietary"]
SHIPS: Final[tuple[Ship, ...]] = ("private", "permissive", "proprietary")
VERDICTS: Final[tuple[Verdict, ...]] = (
    "allow",
    "vendor-with-notice",
    "dynamic-link-only",
    "clean-room",
    "avoid",
)
"""From the least to the most restrictive."""


@dataclass(frozen=True)
class Judgement:
    """A table rule, or the verdict reached from one; ``warn`` asks for a warning even on allow."""

    verdict: Verdict
    note: str
    warn: bool = False


@dataclass(frozen=True)
class LicenseTable:
    """``rules/licenses.toml``, with every key in lower case."""

    families: Mapping[str, str]
    """SPDX id to family name."""
    rules: Mapping[str, Mapping[str, Judgement]]
    """SPDX id or family name to its rule for each ship."""
    exceptions: Mapping[str, str]
    """Known ``WITH`` exception to the family it relaxes the base license to."""
    aliases: Mapping[str, str]
    """A name a tool prints to its SPDX id."""
    qualifiers: frozenset[str] = frozenset()
    """Classifiers that say something about a license without naming one."""


def _verdict_of(value: object) -> Verdict:
    for known in VERDICTS:
        if known == value:
            return known
    raise ValueError(f"unknown verdict {value!r}")


def _rule(raw: object) -> Judgement:
    if not is_object(raw):
        raise ValueError("a rule must be a table")
    note, warn = raw.get("note"), raw.get("warn", False)
    if not isinstance(note, str) or not isinstance(warn, bool):
        raise ValueError("a rule needs a string note and a boolean warn")
    return Judgement(_verdict_of(raw.get("verdict")), note, warn)


def _ship_rules(raw: object) -> dict[str, Judgement]:
    if not is_object(raw):
        raise ValueError("rules must be tables")
    missing = [ship for ship in SHIPS if ship not in raw]
    if missing:
        raise ValueError(f"a rule lacks ships: {', '.join(missing)}")
    return {ship: _rule(raw[ship]) for ship in SHIPS}


def _lowered(raw: object, where: str) -> dict[str, str]:
    if not is_object(raw) or not all(isinstance(v, str) for v in raw.values()):
        raise ValueError(f"{where} must map names to strings")
    return {key.lower(): str(value) for key, value in raw.items()}


def _qualifiers(raw: object) -> frozenset[str]:
    if not is_list(raw) or not all(isinstance(item, str) for item in raw):
        raise ValueError("qualifiers must list strings")
    return frozenset(str(item).lower() for item in raw)


def parse_table(text: str) -> LicenseTable:
    """Read the table from TOML text. Raises ``ValueError`` when it is malformed."""
    data: dict[str, object] = tomllib.loads(text)
    families = data.get("families")
    rules = data.get("rules")
    if not is_object(families) or not is_object(rules):
        raise ValueError("licenses table needs [families] and [rules]")
    by_id: dict[str, str] = {}
    for family, ids in families.items():
        if not is_list(ids) or not all(isinstance(i, str) for i in ids):
            raise ValueError(f"family {family} must list SPDX ids")
        by_id.update({str(i).lower(): family for i in ids})
    return LicenseTable(
        families=by_id,
        rules={key.lower(): _ship_rules(value) for key, value in rules.items()},
        exceptions=_lowered(data.get("exceptions", {}), "[exceptions]"),
        aliases=_lowered(data.get("aliases", {}), "[aliases]"),
        qualifiers=_qualifiers(data.get("qualifiers", [])),
    )


def load_table(path: Path = RULES_PATH) -> LicenseTable:
    """Read ``rules/licenses.toml``."""
    return parse_table(path.read_text(encoding="utf-8"))
