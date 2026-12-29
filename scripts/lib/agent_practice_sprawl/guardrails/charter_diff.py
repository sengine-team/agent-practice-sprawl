"""Weakenings between two charters of one module."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from agent_practice_sprawl.config import Module
SIBLING_FIELDS: Final = frozenset({"consumers", "may_import"})


@dataclass(frozen=True)
class Weakening:
    """One limit, cap, charter, exception or baseline entry weakened vs HEAD."""

    identity: str
    before: str
    after: str


def _compare_owns_writes(
    pfx: str, before: Sequence[str], after: Sequence[str], out: list[Weakening]
) -> None:
    """Any ``owns_writes`` change: an added claim lets more writes pass, a removed one hides others'."""
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    if added and removed:
        out.append(
            Weakening(f"{pfx}.owns_writes", ", ".join(removed), ", ".join(added))
        )
    elif added:
        out.append(Weakening(f"{pfx}.owns_writes", "none", f"added {', '.join(added)}"))
    elif removed:
        out.append(Weakening(f"{pfx}.owns_writes", ", ".join(removed), "removed"))


def _list_weakening(
    where: str,
    before: tuple[str, ...] | None,
    after: tuple[str, ...] | None,
    siblings: frozenset[str],
) -> Weakening | None:
    """The names a charter list gained, or that it stopped restricting."""
    if before is None:
        return None
    if after is None:
        return Weakening(where, "restricted", "unrestricted")
    added = sorted(set(after) - set(before) - siblings)
    return Weakening(where, "none", f"added {', '.join(added)}") if added else None


def _exception_weakenings(
    pfx: str, before: Module, after: Module
) -> Iterator[Weakening]:
    old_ex = {(e.import_, e.from_): e.expires for e in before.exceptions}
    for exc in after.exceptions:
        where = f"{pfx}.exceptions.{exc.import_}"
        old = old_ex.get((exc.import_, exc.from_))
        if old is None:
            yield Weakening(where, "none", "added")
        elif exc.expires > old:
            yield Weakening(
                f"{where}.expires", old.isoformat(), exc.expires.isoformat()
            )


def compare_module_charter(
    before: Module,
    after: Module,
    out: list[Weakening],
    *,
    check_budget: bool = True,
    sibling_names: frozenset[str] = frozenset(),
) -> None:
    """Check one module (or split child) for budget or charter weakenings vs ``before``."""
    pfx = f"module.{after.name}"
    if check_budget and after.budget_lines > before.budget_lines:
        out.append(
            Weakening(
                f"{pfx}.budget_lines", str(before.budget_lines), str(after.budget_lines)
            )
        )
    for name in ("capabilities", "consumers", "may_import", "public", "external"):
        old_val: tuple[str, ...] | None = getattr(before, name)
        new_val: tuple[str, ...] | None = getattr(after, name)
        siblings = sibling_names if name in SIBLING_FIELDS else frozenset[str]()
        if found := _list_weakening(f"{pfx}.{name}", old_val, new_val, siblings):
            out.append(found)
    old_cycles = {a.module for a in before.cycles_allowed}
    if new_cycles := sorted({a.module for a in after.cycles_allowed} - old_cycles):
        out.append(
            Weakening(f"{pfx}.cycles_allowed", "none", f"added {', '.join(new_cycles)}")
        )
    _compare_owns_writes(pfx, before.owns_writes, after.owns_writes, out)
    out.extend(_exception_weakenings(pfx, before, after))
