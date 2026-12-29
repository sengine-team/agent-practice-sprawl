"""Judge one module split: no file dropped, no limit loosened."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.guardrails.charter_diff import (
    Weakening,
    compare_module_charter,
)
from agent_practice_sprawl.guardrails.coverage import (
    TESTS_MODULE,
    UNASSIGNED,
    RepoFiles,
    module_covered_by,
)
from agent_practice_sprawl.lines import module_of, module_of_test

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.config import Config, Module
MAX_LISTED: Final = 5


@dataclass(frozen=True)
class ModuleSplit:
    """One candidate module split evaluated against HEAD."""

    parent: str
    children: tuple[tuple[str, int], ...]
    before_budget: int
    after_budget: int
    verified: bool
    reasons: tuple[str, ...] = ()

    @property
    def delta(self) -> int:
        return self.after_budget - self.before_budget


@dataclass
class SplitEnv:
    head: Config
    cur: Config
    files: RepoFiles | None
    new_unassigned: list[str]
    out: list[Weakening]
    reported_dropped: set[str] = field(default_factory=set)
    verified: list[ModuleSplit] = field(default_factory=list)
    blocked: list[ModuleSplit] = field(default_factory=list)

    def weaken(self, ident: str, before: str, after: str) -> None:
        self.out.append(Weakening(ident, before, after))


def short_list(items: Sequence[str]) -> str:
    shown, extra = ", ".join(items[:MAX_LISTED]), len(items) - MAX_LISTED
    return f"{shown} and {extra} more" if extra > 0 else shown


def _dropped_files(
    env: SplitEnv, parent_name: str, targets: frozenset[str] | None
) -> list[str]:
    if env.files is None:
        return []
    src = [
        p
        for p in env.files.cur_source
        if module_of(env.head, p) == parent_name
        and (
            module_of(env.cur, p) == UNASSIGNED
            if targets is None
            else module_of(env.cur, p) not in targets
        )
    ]
    tst = [
        p
        for p in env.files.cur_test
        if module_of_test(env.head, p) == parent_name
        and (
            parent_name != TESTS_MODULE
            and module_of_test(env.cur, p) in (None, TESTS_MODULE)
            if targets is None
            else module_of_test(env.cur, p) not in targets
        )
    ]
    return sorted([*src, *tst])


def _has_claimed_file(cur: Config, files: RepoFiles, name: str) -> bool:
    return any(module_of(cur, p) == name for p in files.cur_source) or any(
        module_of_test(cur, t) == name for t in files.cur_test
    )


def _check_split_files(
    env: SplitEnv,
    parent_name: str,
    added: Sequence[Module],
    names: frozenset[str],
    reasons: list[str],
) -> None:
    if env.files is None:
        return
    if dropped := _dropped_files(env, parent_name, names):
        env.reported_dropped.update(dropped)
        reasons.append(f"dropped files: {short_list(dropped)}")
        env.weaken(
            f"module.{parent_name}.split",
            "all prior paths covered",
            f"dropped {short_list(dropped)}",
        )
    for child in added:
        if not _has_claimed_file(env.cur, env.files, child.name):
            reasons.append(f"empty split child {child.name} matches no files")
            env.weaken(
                f"module.{child.name}.paths",
                "non-empty split child",
                "matches no files",
            )
    if env.new_unassigned:
        reasons.append(f"hidden unassigned growth: {short_list(env.new_unassigned)}")


def _evaluate_split(
    env: SplitEnv, parent: Module, kept: Module | None, added: Sequence[Module]
) -> ModuleSplit:
    mods = ([kept] if kept is not None else []) + list(added)
    names = frozenset(m.name for m in mods)
    after = sum(m.budget_lines for m in mods)
    reasons: list[str] = []
    if (
        kept is not None
        and (kept.paths != parent.paths or kept.tests != parent.tests)
        and not module_covered_by(kept, parent)
    ):
        reasons.append(f"kept module {kept.name} widened paths outside {parent.name}")
        env.weaken(
            f"module.{kept.name}.paths", "same or narrower", "widened during split"
        )
    if after > parent.budget_lines:
        delta = after - parent.budget_lines
        joined = ", ".join(m.name for m in mods)
        reasons.append(
            f"net-positive budget raise: {after} > {parent.budget_lines} (+{delta})"
        )
        env.weaken(
            f"module.{parent.name}.split",
            f"budget {parent.budget_lines}",
            f"split [{joined}] budget {after} (+{delta})",
        )
    _check_split_files(env, parent.name, added, names, reasons)
    charter_out: list[Weakening] = []
    for child in mods:
        compare_module_charter(
            parent, child, charter_out, check_budget=False, sibling_names=names
        )
    env.out.extend(charter_out)
    reasons.extend(f"{w.identity}: {w.before} -> {w.after}" for w in charter_out)
    return ModuleSplit(
        parent.name,
        tuple((m.name, m.budget_lines) for m in mods),
        parent.budget_lines,
        after,
        not reasons,
        tuple(reasons),
    )


def check_parent(
    env: SplitEnv, parent: Module, kept: Module | None, added: Sequence[Module]
) -> bool:
    if kept is not None and not added:
        compare_module_charter(parent, kept, env.out)
        if kept.paths == parent.paths and kept.tests == parent.tests:
            return False
        if dropped := _dropped_files(env, parent.name, None):
            env.reported_dropped.update(dropped)
            env.weaken(
                f"module.{parent.name}.paths",
                "covered",
                f"dropped {short_list(dropped)}",
            )
        return True
    if kept is None and not added:
        env.weaken(f"module.{parent.name}", f"budget {parent.budget_lines}", "removed")
    elif kept is None and len(added) == 1:
        only = added[0]
        reason = f"split requires at least 2 modules (got only {only.name})"
        env.blocked.append(
            ModuleSplit(
                parent.name,
                ((only.name, only.budget_lines),),
                parent.budget_lines,
                only.budget_lines,
                False,
                (reason,),
            )
        )
        env.weaken(
            f"module.{parent.name}.split", f"budget {parent.budget_lines}", reason
        )
    else:
        verdict = _evaluate_split(env, parent, kept, added)
        (env.verified if verdict.verified else env.blocked).append(verdict)
    return True
