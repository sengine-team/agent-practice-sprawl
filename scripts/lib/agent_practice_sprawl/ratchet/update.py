"""Lower a baseline to what was measured, or record an accepted value."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, NamedTuple

from agent_practice_sprawl.baseline import Baseline, Entry
from agent_practice_sprawl.config import BOUNDARY_EDGE_SECTIONS, MIN_REASON_WORDS
from agent_practice_sprawl.findings import judged_sections

if TYPE_CHECKING:
    from collections.abc import Sequence, Set
    from datetime import date

    from agent_practice_sprawl.records import Measurement


class AcceptError(ValueError):
    """``accept`` was given an unknown identity or an unusable reason."""


def copy(b: Baseline) -> dict[str, dict[str, Entry]]:
    return {
        name: {ident: replace(entry) for ident, entry in ids.items()}
        for name, ids in b.sections.items()
    }


def improve(b: Baseline, m: Measurement, *, only: Set[str] | None = None) -> Baseline:
    """Drop identities that are gone and lower raised values. Never raises.

    Sections whose source did not run or failed are copied unchanged.
    """
    sections = copy(b)
    judged = judged_sections(m) & set(sections)
    for section in judged if only is None else judged & only:
        measured = m.counts.get(section, {})
        sections[section] = {
            ident: replace(entry, value=min(entry.value, measured[ident]))
            for ident, entry in sections[section].items()
            if ident in measured
        }
    return replace(b, sections=sections)


def _normal(reason: str) -> str:
    return " ".join(reason.split()).casefold()


class Acceptance(NamedTuple):
    """Why a value is accepted, the day it was, and when that ends."""

    reason: str
    today: date
    expires: date | None = None


def accept(
    b: Baseline,
    m: Measurement,
    section: str,
    identity: str | Sequence[str] | None,
    why: Acceptance,
) -> Baseline:
    """Record measured values for one or more identities with a reason and a date.

    With ``identity`` None, record every measured identity the section's
    baseline lacks, under the one reason, as ``accept exceptions`` does.
    Raises ``AcceptError`` when the identity is not in the current
    measurement, there is no new identity, the reason has fewer than 5
    words, or the reason repeats one already in the baseline.
    """
    if section in BOUNDARY_EDGE_SECTIONS and section not in judged_sections(m):
        raise AcceptError(f"{section} was not completely measured")
    measured = m.counts.get(section, {})
    known = b.sections.get(section, {})
    if identity is None:
        idents = sorted(set(measured) - set(known))
    elif isinstance(identity, str):
        idents = [identity]
    else:
        idents = list(dict.fromkeys(identity))
    if not idents:
        raise AcceptError(f"{section} has no new identity to accept")
    for ident in idents:
        if ident not in measured:
            raise AcceptError(f"{section}/{ident} is not in the current measurement")
    if len(why.reason.split()) < MIN_REASON_WORDS:
        raise AcceptError(f"the reason needs at least {MIN_REASON_WORDS} words")
    used = {
        _normal(entry.reason)
        for ids in b.sections.values()
        for entry in ids.values()
        if entry.reason is not None
    }
    if _normal(why.reason) in used:
        raise AcceptError("the reason must differ from every reason in the baseline")
    sections = copy(b)
    exp_text = None if why.expires is None else why.expires.isoformat()
    for ident in idents:
        sections.setdefault(section, {})[ident] = Entry(
            value=measured[ident],
            reason=why.reason.strip(),
            accepted=why.today.isoformat(),
            expires=exp_text,
        )
    return replace(b, sections=sections)
