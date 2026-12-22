"""The library-search report: one Markdown table of candidates and a verdict section to fill in."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.reuse.spdx import judge

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import date

    from agent_practice_sprawl.library_search.library_search import Candidate, Found
    from agent_practice_sprawl.reuse.license_table import LicenseTable
    from agent_practice_sprawl.reuse_config import Ship

_SOURCE_NAMES: Final = {
    "pypi": "pypi (search.ecosyste.ms)",
    "npm": "npm (registry.npmjs.org)",
    "crates": "crates (crates.io)",
    "github": "github (api.github.com, no token)",
}
_GITHUB_NOTE: Final = (
    "GitHub search ran without a token. Unauthenticated search is rate-limited, "
    "so a busy minute can return nothing."
)
_NO_VERDICT: Final = "No verdict possible: sources unavailable."
_UNKNOWN_LICENSE: Final = "unknown: deps.dev failed"


@dataclass(frozen=True)
class Header:
    """What the report says about the question, not about the answers."""

    need: str
    terms: str
    day: date
    queried: Sequence[str]
    ship: Ship


_UNSAFE_LINK: Final = re.compile(r"[()\s]")


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "/").split())


def _number(value: float | int | None) -> str:
    return "-" if value is None else f"{value:g}"


def _license_cell(c: Candidate, ship: Ship, table: LicenseTable) -> str:
    """``<license>: <verdict>``; ``unknown`` when deps.dev failed and nothing else named one."""
    if not c.license and any(n.startswith("deps.dev") for n in c.notes):
        return _UNKNOWN_LICENSE
    verdict = judge(c.license, ship, table).verdict
    return f"{c.license or 'none listed'}: {verdict}"


def _row(c: Candidate, ship: Ship, table: LicenseTable) -> str:
    license_cell = _license_cell(c, ship, table)
    link = _cell(c.url)
    linkable = link.startswith("https://") and not _UNSAFE_LINK.search(c.url)
    name = _cell(c.name)
    cells = [
        f"[{name}]({link})" if linkable else name,
        _cell(license_cell),
        _cell(c.last_release) or "-",
        _number(c.scorecard),
        _number(c.maintained),
        _number(c.advisories),
        _number(c.dependents),
    ]
    return "| " + " | ".join(cells) + " |"


def _fixed(name: str, hint: str) -> str:
    return f"| {name} | {hint} | - | - | - | - | - |"


def render_report(header: Header, found: Found, table: LicenseTable) -> str:
    """The candidate report in Markdown, with an empty verdict section to fill in."""
    queried, ship = header.queried, header.ship
    names = ", ".join(_SOURCE_NAMES.get(q, q) for q in queried)
    lines = [
        "# Library search",
        "",
        f"- Need: {header.need or '(not given)'}",
        f"- Terms: {header.terms}",
        f"- Date: {header.day.isoformat()}",
        f"- Ships as: {ship}",
        f"- Sources queried: {names}",
        f"- Sources failed: {'; '.join(found.failed) or 'none'}",
    ]
    if "github" in queried:
        lines += ["", _GITHUB_NOTE]
    if queried and len(found.failed) == len(queried):
        lines += ["", _NO_VERDICT]
    lines += [
        "",
        f"| Candidate | License: verdict when shipping {ship} | Last release "
        "| Scorecard | Maintained | Advisories | Dependents |",
        "|---|---|---|---|---|---|---|",
        *(_row(c, ship, table) for c in found.candidates),
        _fixed("standard library", "check the standard library first"),
        _fixed("do nothing", "skip building it"),
    ]
    lines += [
        "",
        "Ranked by Scorecard overall. Usage (npm weekly downloads, crates "
        "downloads, GitHub stars) mixes units and only breaks ties.",
    ]
    notes = [f"{_cell(c.name)}: {n}" for c in found.candidates for n in c.notes]
    if notes:
        lines += ["", "Missing facts:", *(f"- {_cell(n)}" for n in notes)]
    return "\n".join([*lines, "", "## Verdict and reason", "", ""])
