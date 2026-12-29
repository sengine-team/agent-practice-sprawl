"""Weakenings of the saved baseline since ``HEAD``."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.baseline import (
    BASELINE_PATH,
    Baseline,
    BaselineError,
    parse_baseline,
)
from agent_practice_sprawl.config import is_residual_pair
from agent_practice_sprawl.guardrails.charter_diff import Weakening
from agent_practice_sprawl.readers.gitcalls import run_git

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from pathlib import Path

    from agent_practice_sprawl.baseline import Entry, Seen


def text_at_head(root: Path, rel_path: str) -> str | None:
    out = run_git(root, "show", f"HEAD:./{rel_path}")
    return None if out is None else out.decode("utf-8", errors="replace")


def _first_seen_weakenings(
    head: Mapping[str, Mapping[str, Seen]],
    cur: Mapping[str, Mapping[str, Seen]],
    out: list[Weakening],
) -> None:
    for section, ids in sorted(head.items()):
        now = cur.get(section, {})
        for ident, old in sorted(ids.items()):
            current = now.get(ident)
            where = f"baseline:first_seen/{section}/{ident}"
            if current is None:
                out.append(Weakening(where, f"{old.date} ({old.value})", "removed"))
            elif current.date > old.date or current.value > old.value:
                out.append(
                    Weakening(
                        where,
                        f"{old.date} ({old.value})",
                        f"{current.date} ({current.value})",
                    )
                )


def _review_new_section_entry(section: str, ident: str, entry: Entry) -> bool:
    return entry.accepted is not None or is_residual_pair(section, ident)


def _entry_weakenings(where: str, old: Entry, entry: Entry) -> Iterator[Weakening]:
    if entry.value > old.value:
        yield Weakening(where, str(old.value), str(entry.value))
    if old.expires is None:
        return
    if entry.expires is None or entry.expires > old.expires:
        yield Weakening(
            f"{where}.expires",
            old.expires,
            "none" if entry.expires is None else entry.expires,
        )


def _section_weakenings(
    section: str, before: Mapping[str, Entry] | None, ids: Mapping[str, Entry]
) -> Iterator[Weakening]:
    for ident, entry in sorted(ids.items()):
        where = f"baseline:{section}/{ident}"
        old = None if before is None else before.get(ident)
        if old is not None:
            yield from _entry_weakenings(where, old, entry)
        elif before is not None or _review_new_section_entry(section, ident, entry):
            yield Weakening(where, "none", str(entry.value))


def baseline_weakenings(root: Path, cur: Baseline, out: list[Weakening]) -> None:
    head_text = text_at_head(root, BASELINE_PATH.as_posix())
    if head_text is None:
        return
    if not (root / BASELINE_PATH).is_file():
        out.append(Weakening("baseline", "present", "deleted"))
        return
    try:
        head = parse_baseline(head_text) if head_text else Baseline(sections={})
    except BaselineError:
        return
    _first_seen_weakenings(head.first_seen, cur.first_seen, out)
    for section, ids in sorted(cur.sections.items()):
        out.extend(_section_weakenings(section, head.sections.get(section), ids))
