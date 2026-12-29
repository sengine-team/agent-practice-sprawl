"""Deterministic net-negative module split verification for anti-auto-growth guardrails."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.guardrails.charter_diff import Weakening
from agent_practice_sprawl.guardrails.coverage import (
    TESTS_MODULE,
    UNASSIGNED,
    RepoFiles,
    module_covered_by,
)
from agent_practice_sprawl.guardrails.split_check import (
    ModuleSplit,
    SplitEnv,
    check_parent,
    short_list,
)
from agent_practice_sprawl.lines import module_of, module_of_test

if TYPE_CHECKING:
    from agent_practice_sprawl.config import Config, Module


def _partition_added(
    head: Config, cur: Config
) -> tuple[dict[str, list[Module]], list[Module]]:
    head_names = {m.name for m in head.modules}
    by_parent: dict[str, list[Module]] = {}
    unmatched: list[Module] = []
    for mod in cur.modules:
        if mod.name in head_names:
            continue
        parent = next((p for p in head.modules if module_covered_by(mod, p)), None)
        if parent is None:
            unmatched.append(mod)
        else:
            by_parent.setdefault(parent.name, []).append(mod)
    return by_parent, unmatched


def _unmatched_steals_prior(env: SplitEnv, mod: Module) -> bool:
    if env.files is None:
        return False
    return any(
        module_of(env.cur, p) == mod.name and module_of(env.head, p) != UNASSIGNED
        for p in env.files.cur_source
    ) or any(
        module_of_test(env.cur, t) == mod.name
        and module_of_test(env.head, t) not in (None, TESTS_MODULE)
        for t in env.files.cur_test
    )


def analyze_module_changes(
    head: Config, cur: Config, files: RepoFiles | None, out: list[Weakening]
) -> tuple[tuple[ModuleSplit, ...], tuple[ModuleSplit, ...]]:
    """Compare ``head.modules`` vs ``cur.modules``, verifying net-negative splits."""
    new_un = (
        sorted(
            {p for p in files.cur_source if module_of(cur, p) == UNASSIGNED}
            - files.head_unassigned
        )
        if files is not None
        else []
    )
    env = SplitEnv(head, cur, files, new_un, out)
    by_parent, unmatched = _partition_added(head, cur)
    out.extend(
        Weakening(f"module.{m.name}.budget_lines", "none", str(m.budget_lines))
        for m in unmatched
        if m.budget_lines > 0 and _unmatched_steals_prior(env, m)
    )
    cur_by_name = {m.name: m for m in cur.modules}
    changed = bool(unmatched or by_parent)
    for parent in head.modules:
        if check_parent(
            env, parent, cur_by_name.get(parent.name), by_parent.get(parent.name, ())
        ):
            changed = True
    if changed and (extra := [p for p in new_un if p not in env.reported_dropped]):
        env.weaken(
            "module.unassigned",
            "0 new unassigned",
            f"hidden unassigned growth: {short_list(extra)}",
        )
    return tuple(env.verified), tuple(env.blocked)


def format_split_note(split: ModuleSplit) -> str:
    """Format one verified split as an INFO diagnostic line."""
    names = ", ".join(name for name, _ in split.children)
    kind = "net-negative" if split.delta < 0 else "budget-preserving"
    delta = f"{split.delta:+d}" if split.delta != 0 else "0"
    return f"module-split {split.parent} -> {names}: verified {kind} split (budget {split.before_budget} -> {split.after_budget}, delta {delta})"
