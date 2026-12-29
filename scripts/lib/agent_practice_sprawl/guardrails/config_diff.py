"""Compare a repo's current ``agent-practice-sprawl.toml`` against ``HEAD`` for weakenings."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.guardrails.charter_diff import Weakening
from agent_practice_sprawl.guardrails.limit_diff import (
    compare_numeric_limits,
    compare_sections_and_smells,
)
from agent_practice_sprawl.guardrails.permission_diff import compare_import_permissions
from agent_practice_sprawl.guardrails.rule_diff import (
    compare_contracts_and_adr_trace,
    compare_exceptions_and_rules,
    compare_generators_and_schemas,
    compare_hygiene_and_licenses,
)
from agent_practice_sprawl.guardrails.shape_diff import compare_lists, compare_modshape
from agent_practice_sprawl.guardrails.signoffs import compare_signoffs, read_signoffs
from agent_practice_sprawl.guardrails.splits import analyze_module_changes

if TYPE_CHECKING:
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.guardrails.coverage import RepoFiles
    from agent_practice_sprawl.guardrails.split_check import ModuleSplit


def config_weakenings(
    head: Config,
    cur: Config,
    head_text: str,
    cur_text: str,
    files: RepoFiles | None = None,
) -> tuple[list[Weakening], bool, tuple[ModuleSplit, ...], tuple[ModuleSplit, ...]]:
    """Return config weakenings, mode downgrade flag, and verified/blocked splits."""
    out: list[Weakening] = []
    mode_downgraded = False
    if head.mode == "enforce" and cur.mode == "observe":
        out.append(Weakening("growth.mode", '"enforce"', '"observe"'))
        mode_downgraded = True
    compare_numeric_limits(head, cur, out)
    compare_lists(head, cur, out)
    compare_sections_and_smells(head, cur, out)
    compare_hygiene_and_licenses(head, cur, out)
    verified, blocked = analyze_module_changes(head, cur, files, out)
    compare_import_permissions(head, cur, out)
    compare_signoffs(read_signoffs(head_text), read_signoffs(cur_text), out)
    compare_exceptions_and_rules(head, cur, out)
    compare_contracts_and_adr_trace(head, cur, out)
    compare_generators_and_schemas(head, cur, out)
    compare_modshape(head, cur, out)
    return out, mode_downgraded, verified, blocked
