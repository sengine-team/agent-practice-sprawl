"""Read the approval lines a config carries, and find ones that changed."""

from __future__ import annotations

import datetime
import tomllib
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.guardrails.charter_diff import Weakening
from agent_practice_sprawl.jsonshape import is_list, is_object

if TYPE_CHECKING:
    from collections.abc import Mapping
SIGNOFF_KEY: Final = "ceiling_signoff"
ISO_DATE_LEN: Final = len("YYYY-MM-DD")


def _parse_iso(value: object) -> datetime.date | None:
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str) and len(value) == ISO_DATE_LEN:
        try:
            return datetime.date.fromisoformat(value)
        except ValueError:
            return None
    return None


def read_signoffs(text: str) -> dict[str, datetime.date | None]:
    """Map module name -> signoff expires (None means no expiry) from raw TOML text."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}
    raw = data.get("module")
    if not is_list(raw):
        return {}
    found: dict[str, datetime.date | None] = {}
    for item in raw:
        if not is_object(item):
            continue
        name, signoff = item.get("name"), item.get(SIGNOFF_KEY)
        if isinstance(name, str) and is_object(signoff):
            found[name] = _parse_iso(signoff.get("expires"))
    return found


def compare_signoffs(
    head_signoffs: Mapping[str, datetime.date | None],
    cur_signoffs: Mapping[str, datetime.date | None],
    out: list[Weakening],
) -> None:
    for name, after_exp in sorted(cur_signoffs.items()):
        if name not in head_signoffs:
            out.append(Weakening(f"module.{name}.{SIGNOFF_KEY}", "none", "added"))
            continue
        before_exp = head_signoffs[name]
        if before_exp is not None and (after_exp is None or after_exp > before_exp):
            out.append(
                Weakening(
                    f"module.{name}.{SIGNOFF_KEY}.expires",
                    before_exp.isoformat(),
                    "none" if after_exp is None else after_exp.isoformat(),
                )
            )
