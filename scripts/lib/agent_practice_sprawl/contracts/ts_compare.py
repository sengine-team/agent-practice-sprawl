"""Compare the entry points of one package at two commits."""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.contracts.ts_differences import export_differences, findings
from agent_practice_sprawl.contracts.ts_exports import Exports

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agent_practice_sprawl.contracts.ts_entries import Entry


class Compared(NamedTuple):
    """Findings, a note on what was not mapped, and removals HEAD no longer shows."""

    counts: dict[str, int]
    note: str | None = None
    restored: tuple[str, ...] = ()


type Check = tuple[Exports, list[Exports]]
"""What a consumer had, and the HEAD entries that now serve it."""


def _mapped(entries: Mapping[str, Entry], subpath: str) -> list[Exports]:
    """The exports of each mapped entry of ``subpath``, in label order."""
    return [
        entry.exports
        for _, entry in sorted(entries.items())
        if entry.subpath == subpath and entry.exports is not None
    ]


def _replaced(
    base: Mapping[str, Entry], head: Mapping[str, Entry]
) -> tuple[set[str], list[Check]]:
    """Check each base entry against its counterpart; also the lost labels.

    The counterpart is the HEAD entry with the same label, else the mapped
    entries of its subpath. It is lost when that label, or every entry that
    replaced it, no longer maps.
    """
    lost: set[str] = set()
    checks: list[Check] = []
    for label, was in sorted(base.items()):
        if was.exports is None:
            continue
        now = head.get(label)
        peers = _mapped(head, was.subpath)
        others = [name for name, e in head.items() if e.subpath == was.subpath]
        if now is not None and now.exports is None:
            lost.add(label)
        elif now is not None and now.exports is not None:
            checks.append((was.exports, [now.exports]))
        elif others and not peers:
            lost.update(others)
        else:
            checks.append((was.exports, peers))
    return lost, checks


def _added(base: Mapping[str, Entry], head: Mapping[str, Entry]) -> list[Check]:
    """A new entry of a subpath must keep what every base entry of it offered."""
    checks: list[Check] = []
    for label in sorted(head.keys() - base.keys()):
        now = head[label].exports
        variants = _mapped(base, head[label].subpath)
        if now is None or not variants:
            continue
        shared = set(variants[0]).intersection(*variants[1:])
        old = {
            name: next(
                (v[name] for v in variants if v[name] == now.get(name)),
                variants[0][name],
            )
            for name in shared
        }
        checks.append((old, [now]))
    return checks


def _unmapped(base: Mapping[str, Entry], head: Mapping[str, Entry]) -> list[str]:
    """Each entry that one side could not map, HEAD's first."""
    found = [
        f"{label} -> {', '.join(entry.paths)}"
        for label, entry in head.items()
        if entry.exports is None
    ]
    found += [
        f"{label} -> {', '.join(entry.paths)} at merge-base"
        for label, entry in base.items()
        if entry.exports is None
        and (label not in head or head[label].exports is not None)
    ]
    return found


def compare_entries(
    package: str, base: Mapping[str, Entry], head: Mapping[str, Entry]
) -> Compared:
    """Compare entry by entry, and report each name once, ``removed`` first.

    A lost entry is its own finding; its names are not also reported as
    removed, since they could not be read at HEAD.
    """
    lost, checks = _replaced(base, head)
    differences: dict[str, str] = {}
    for old, news in [*checks, *_added(base, head)]:
        for name, message in export_differences(old, news).items():
            if message == "removed" or name not in differences:
                differences[name] = message
    found = findings(package, differences)
    found.update(
        {
            f"{package}{ID_SEP}{label}: no longer maps to one source file": 1
            for label in sorted(lost)
        }
    )
    missing = _unmapped(base, head)
    if not missing:
        return Compared(found)
    exported = {name for e in head.values() for name in e.exports or {}}
    restored = findings(package, dict.fromkeys(exported, "removed"))
    covered = any(entry.exports is not None for entry in head.values())
    how = "partly covered" if covered else "not covered"
    note = f"contract-drift {how} for {package}: cannot map {', '.join(missing)} to one source file"
    return Compared(found, note, tuple(sorted(restored.keys() - found.keys())))
