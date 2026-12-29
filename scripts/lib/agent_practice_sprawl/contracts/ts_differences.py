"""What changed between two sets of exports."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agent_practice_sprawl.contracts.ts_exports import Exports
MAX_MESSAGE: Final = 160
OPTIONAL: Final = re.compile(r"([\w$]+)\?:")


def compare_exports(
    package: str, old: Exports, *news: Mapping[str, str]
) -> dict[str, int]:
    """Findings for removed, changed or newly required exports.

    With several ``news``, a declaration that any of them keeps is unchanged.
    """
    return findings(package, export_differences(old, news))


def findings(package: str, differences: Mapping[str, str]) -> dict[str, int]:
    return {
        f"{package}{ID_SEP}{name}: {message}": 1
        for name, message in sorted(differences.items())
    }


def export_differences(
    old: Exports, news: Sequence[Mapping[str, str]]
) -> dict[str, str]:
    found: dict[str, str] = {}
    for name, was in old.items():
        now = [new[name] for new in news if name in new]
        if not now:
            found[name] = "removed"
        elif was in now:
            continue
        elif _now_required(was, now[0]):
            found[name] = "now required"
        else:
            found[name] = f"changed: {was} -> {now[0]}"[:MAX_MESSAGE]
    return found


def _now_required(was: str, now: str) -> bool:
    optional = set(OPTIONAL.findall(was)) - set(OPTIONAL.findall(now))
    loose = OPTIONAL.sub(r"\1:", was)
    return bool(optional) and loose == now
