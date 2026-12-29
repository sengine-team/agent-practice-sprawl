"""Weakenings of the comparison branch, number limits, section severities and smell settings."""

from __future__ import annotations

from itertools import product
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.weakening.charter_diff import Weakening

if TYPE_CHECKING:
    from agent_practice_sprawl.config import Config, HardLimits

EXCEPTION_SECTION: Final = "exceptions"
DEFAULT_FAIL_SECTIONS: Final = frozenset(
    {
        "functions", "clones", "edges", EXCEPTION_SECTION,
        "arch-dead-shim", "arch-api-break", "arch-dead-code",
        "boundary", "module-capability",
        "module-budget", "redesign-due", "accepted-cap",
    }
)  # fmt: skip
SMELL_RANK: Final[dict[str, int]] = {"off": 0, "warn": 1, "fail": 2}


def opt_int_raised(head: int | None, cur: int | None) -> bool:
    return head is not None and (cur is None or cur > head)


def compare_numeric_limits(head: Config, cur: Config, out: list[Weakening]) -> None:
    groups = (
        (
            "growth",
            head,
            cur,
            (
                "cyclomatic_limit",
                "dup_min_lines",
                "warn_lines",
                "test_warn_lines",
                "module_warn_lines",
            ),
        ),
        (
            "guardrails",
            head.guardrails,
            cur.guardrails,
            (
                "max_exceptions",
                "max_accepted",
                "max_batch_accept",
                "default_expiry_days",
                "max_expiry_days",
            ),
        ),
        (
            "hard_limits",
            head.hard_limits,
            cur.hard_limits,
            (
                "hard_max_cyclomatic",
                "hard_max_function_lines",
                "hard_max_module_lines",
                "hard_max_exceptions",
            ),
        ),
    )
    for prefix, h_obj, c_obj, names in groups:
        for name in names:
            before, after = int(getattr(h_obj, name)), int(getattr(c_obj, name))
            if after > before:
                out.append(Weakening(f"{prefix}.{name}", str(before), str(after)))
    if head.base != cur.base:
        out.append(Weakening("growth.base", head.base or "unset", cur.base or "unset"))
    if cur.plan_new_modules > head.plan_new_modules:
        out.append(
            Weakening(
                "plans.new_modules",
                str(head.plan_new_modules),
                str(cur.plan_new_modules),
            )
        )
    if opt_int_raised(head.module_decision_limit, cur.module_decision_limit):
        after = cur.module_decision_limit
        out.append(
            Weakening(
                "growth.module_decision_limit",
                str(head.module_decision_limit),
                "unset" if after is None else str(after),
            )
        )
    if cur.reconcile_tolerance > head.reconcile_tolerance:
        out.append(
            Weakening(
                "plans.reconcile_tolerance",
                str(head.reconcile_tolerance),
                str(cur.reconcile_tolerance),
            )
        )
    _compare_hard_limit_languages(head, cur, out)


def _language_limit(limits: HardLimits, lang: str, field_name: str) -> int:
    """The limit ``lang`` has: its own when it sets one, else the shared one."""
    own = limits.languages.get(lang)
    value = None if own is None else getattr(own, field_name)
    return int(getattr(limits, field_name) if value is None else value)


def _compare_hard_limit_languages(
    head: Config, cur: Config, out: list[Weakening]
) -> None:
    fields = ("hard_max_cyclomatic", "hard_max_function_lines", "hard_max_module_lines")
    langs = sorted(head.hard_limits.languages.keys() | cur.hard_limits.languages.keys())
    for lang, name in product(langs, fields):
        before = _language_limit(head.hard_limits, lang, name)
        after = _language_limit(cur.hard_limits, lang, name)
        if after > before:
            where = f"hard_limits.languages.{lang}.{name}"
            out.append(Weakening(where, str(before), str(after)))


def _smell_limits(cfg: Config, smell_id: str) -> tuple[str, int | None]:
    """The severity and threshold one smell has, ``warn`` when it sets none."""
    override = cfg.smells.get(smell_id)
    if override is None:
        return "warn", None
    return override.severity or "warn", override.threshold


def compare_sections_and_smells(
    head: Config, cur: Config, out: list[Weakening]
) -> None:
    for section in sorted(head.section_severity.keys() | cur.section_severity.keys()):
        default = "fail" if section in DEFAULT_FAIL_SECTIONS else "warn"
        before = head.section_severity.get(section, default)
        after = cur.section_severity.get(section, default)
        if before == "fail" and after != "fail":
            out.append(Weakening(f"sections.{section}.severity", before, after))
    for smell_id in sorted(head.smells.keys() | cur.smells.keys()):
        where = f"smells.{smell_id}"
        before_sev, before_th = _smell_limits(head, smell_id)
        after_sev, after_th = _smell_limits(cur, smell_id)
        if SMELL_RANK[after_sev] < SMELL_RANK[before_sev]:
            out.append(Weakening(f"{where}.severity", before_sev, after_sev))
        if opt_int_raised(before_th, after_th):
            new = "unset" if after_th is None else str(after_th)
            out.append(Weakening(f"{where}.threshold", str(before_th), new))
