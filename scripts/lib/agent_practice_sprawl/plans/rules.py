"""The rules a plan must meet: budget, library search, units and sibling sections."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.config import DEFAULT_PLAN_NEW_MODULES
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.plans.budget import (
    BUDGET_HEADING,
    MIN_WORDS,
    budget_problems,
)
from agent_practice_sprawl.plans.impact import RepoView, plan_module_problems
from agent_practice_sprawl.plans.markdown import (
    Section,
    find_section,
    split_sections,
    unfenced,
)
from agent_practice_sprawl.plans.tables import strip_inline_code, words
from agent_practice_sprawl.plans.units import module_names, units_problems

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

EXECPLAN_SIBLINGS: Final = ("Surprises", "Decision log", "Outcomes")
LINK: Final = re.compile(r"\]\(([^)\s]+)\)")
CLARIFY: Final = "[NEEDS CLARIFICATION"
NOT_NEEDED: Final = re.compile(r"not needed:\s*(.*)", re.IGNORECASE)


def _local_link_missing(target: str, root: Path, plan_dir: Path | None) -> bool:
    path = target.split("#", 1)[0]
    if not path or "://" in path or path.startswith("mailto:"):
        return False
    bases = [root] if plan_dir is None else [plan_dir, root]
    return not any((base / path).exists() for base in bases)


def _has_local_link(targets: Sequence[str]) -> bool:
    return any("://" not in t and t.split("#", 1)[0] for t in targets)


def _library_problems(
    section: Section | None, root: Path, plan_dir: Path | None
) -> list[str]:
    if section is None:
        return ['missing "## Library search"']
    body = "\n".join(section.lines)
    targets = LINK.findall(body)
    if _has_local_link(targets):
        return [
            f"library search link not found: {t}"
            for t in targets
            if _local_link_missing(t, root, plan_dir)
        ]
    reason = _not_needed_reason(section.lines)
    if reason is None:
        return ['library search has neither a report link nor "not needed: <reason>"']
    if words(reason) < MIN_WORDS:
        return [
            f'library search "not needed" needs a reason of at least {MIN_WORDS} words'
        ]
    return []


def _not_needed_reason(lines: Sequence[str]) -> str | None:
    """Return the text after ``not needed:``, running on to the next blank line."""
    for index, line in enumerate(lines):
        found = NOT_NEEDED.search(line)
        if found is None:
            continue
        reason = [found.group(1)]
        for follow in lines[index + 1 :]:
            if not follow.strip():
                break
            reason.append(follow)
        return " ".join(reason)
    return None


def _clarify_problems(text: str) -> list[str]:
    return [
        f"{CLARIFY}] marker left on line {number}"
        for number, line in unfenced(text)
        if CLARIFY in strip_inline_code(line)
    ]


def _progress_problems(sections: Sequence[Section]) -> list[str]:
    if find_section(sections, "Progress") is None:
        return []
    return [
        f'"## Progress" needs a "## {name}" section'
        for name in EXECPLAN_SIBLINGS
        if find_section(sections, name) is None
    ]


class PlanRules(NamedTuple):
    """How strictly to read a plan.

    ``new_modules`` is the ``[plans] new_modules`` limit on new modules or
    packages. ``skip_impact`` omits the module budget and test impact checks.
    """

    new_modules: int = DEFAULT_PLAN_NEW_MODULES
    overseer: str | None = None
    skip_impact: bool = False


DEFAULT_RULES: Final = PlanRules()


def lint_plan(
    text: str,
    root: Path,
    plan_dir: Path | None = None,
    *,
    rules: PlanRules = DEFAULT_RULES,
    view: RepoView | None = None,
) -> list[str]:
    """Return one line per problem in a plan; an empty list means it passes.

    ``root`` is the repo root: library-search links and ``agent-practice-sprawl.toml`` module
    names are read from it. A link also resolves from ``plan_dir`` when given.
    A ``## Units`` table also gets the module budget and test impact checks of
    ``planimpact``, which measure ``view``: by default ``root`` read with its
    own config, but the app checkout in sidecar mode.
    """
    sections = split_sections(text)
    budget = find_section(sections, BUDGET_HEADING)
    problems = (
        [f'missing "## {BUDGET_HEADING}"']
        if budget is None
        else budget_problems(budget, text, rules.new_modules, rules.overseer)
    )
    problems += _library_problems(
        find_section(sections, "Library search"), root, plan_dir
    )
    problems += _clarify_problems(text)
    units = find_section(sections, "Units")
    if units is not None:
        problems += units_problems(units, module_names(root))
    if not rules.skip_impact:
        if view is None and (root / CONFIG).is_file():
            view = RepoView(root)
        problems += plan_module_problems(sections, view)
    return [*problems, *_progress_problems(sections)]
