"""Weakenings between two charters of one module."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence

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
        if old_val is None:
            continue
        if new_val is None:
            out.append(Weakening(f"{pfx}.{name}", "restricted", "unrestricted"))
            continue
        allowed = (
            set(old_val) | sibling_names if name in SIBLING_FIELDS else set(old_val)
        )
        if added := sorted(set(new_val) - allowed):
            out.append(Weakening(f"{pfx}.{name}", "none", f"added {', '.join(added)}"))
    old_cycles = {a.module for a in before.cycles_allowed}
    if new_cycles := sorted({a.module for a in after.cycles_allowed} - old_cycles):
        out.append(
            Weakening(f"{pfx}.cycles_allowed", "none", f"added {', '.join(new_cycles)}")
        )
    _compare_owns_writes(pfx, before.owns_writes, after.owns_writes, out)
    old_ex = {(e.import_, e.from_): e.expires for e in before.exceptions}
    for exc in after.exceptions:
        key = (exc.import_, exc.from_)
        if key not in old_ex:
            out.append(Weakening(f"{pfx}.exceptions.{exc.import_}", "none", "added"))
        elif exc.expires > old_ex[key]:
            out.append(
                Weakening(
                    f"{pfx}.exceptions.{exc.import_}.expires",
                    old_ex[key].isoformat(),
                    exc.expires.isoformat(),
                )
            )
