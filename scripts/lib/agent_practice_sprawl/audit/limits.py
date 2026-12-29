"""Limits and functions looser than the base standard."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.audit.model import ConfigLooseness, FunctionFinding
from agent_practice_sprawl.modshape.standards import (
    DEFAULT_MAX_FILES_PER_DIR,
    DEFAULT_MAX_MODULE_DECISIONS,
    DEFAULT_MAX_MODULE_LINES,
    LANGUAGE_STANDARDS,
    language_for_path,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.functions import FunctionMetric


def _strictest_ccn_limit(languages: Sequence[str]) -> int:
    limits = [
        LANGUAGE_STANDARDS[lang].max_func_ccn
        for lang in languages
        if lang in LANGUAGE_STANDARDS and LANGUAGE_STANDARDS[lang].max_func_ccn > 0
    ]
    return min(limits) if limits else 15


def check_config_looseness(
    cfg: Config, languages: Sequence[str]
) -> tuple[ConfigLooseness, ...]:
    settings = (
        (
            "growth.module_decision_limit",
            cfg.module_decision_limit,
            DEFAULT_MAX_MODULE_DECISIONS,
        ),
        ("growth.folder_warn_files", cfg.folder_warn_files, DEFAULT_MAX_FILES_PER_DIR),
        (
            "growth.cyclomatic_limit",
            cfg.cyclomatic_limit,
            _strictest_ccn_limit(languages),
        ),
        ("growth.module_warn_lines", cfg.module_warn_lines, DEFAULT_MAX_MODULE_LINES),
        (
            "hard_limits.hard_max_module_lines",
            cfg.hard_limits.hard_max_module_lines,
            DEFAULT_MAX_MODULE_LINES,
        ),
    )
    findings: list[ConfigLooseness] = []
    for setting, configured, standard in settings:
        if configured is None:
            shown, detail = "unset", f"unset (base standard: {standard})"
        elif configured > standard:
            shown, detail = str(configured), f"{configured} > base standard {standard}"
        else:
            continue
        findings.append(ConfigLooseness(setting, shown, str(standard), detail))
    return tuple(findings)


def check_functions(
    funcs: Sequence[FunctionMetric],
) -> tuple[FunctionFinding, ...]:
    findings: list[FunctionFinding] = []
    for fn in funcs:
        lang = language_for_path(fn.path)
        if lang is None:
            continue
        std = LANGUAGE_STANDARDS.get(lang)
        if std is None or std.max_func_ccn == 0:
            continue
        reasons: list[str] = []
        if fn.ccn > std.max_func_ccn:
            reasons.append(f"ccn {fn.ccn} > {std.max_func_ccn}")
        if fn.nloc > std.max_func_nloc:
            reasons.append(f"nloc {fn.nloc} > {std.max_func_nloc}")
        if fn.params > std.max_func_params:
            reasons.append(f"params {fn.params} > {std.max_func_params}")
        if reasons:
            findings.append(
                FunctionFinding(
                    path=fn.path,
                    name=fn.name,
                    line=fn.line,
                    language=lang,
                    ccn=fn.ccn,
                    max_ccn=std.max_func_ccn,
                    nloc=fn.nloc,
                    max_nloc=std.max_func_nloc,
                    params=fn.params,
                    max_params=std.max_func_params,
                    reasons=tuple(reasons),
                )
            )
    findings.sort(key=lambda item: (-item.ccn, -item.nloc, item.path, item.line))
    return tuple(findings)
