"""Guaranteed hard fail levels: un-overridable absolute ceilings in enforce mode."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import CHARTERLESS_MODULES, HardLimits
from agent_practice_sprawl.findings import Finding

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.records import Measurement

EXCEPTION_SECTION: Final = "exceptions"
HARD_LIMIT_KIND: Final = "hard-limit"

EXT_LANGUAGE: Final[dict[str, str]] = {
    ".py": "python",
    ".pyi": "python",
    ".rs": "rust",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".sh": "bash",
    ".bash": "bash",
    ".c": "c",
    ".h": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".hxx": "cpp",
    ".go": "go",
    ".java": "java",
    ".rb": "ruby",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".swift": "swift",
    ".cs": "csharp",
    ".php": "php",
    ".lua": "lua",
    ".qml": "qml",
}


def language_of(path_or_ext: str) -> str | None:
    """Return the canonical language name for a repo path or file suffix."""
    suffix = (
        path_or_ext.lower()
        if path_or_ext.startswith(".")
        else PurePosixPath(path_or_ext).suffix.lower()
    )
    return EXT_LANGUAGE.get(suffix)


def effective_hard_limit(
    hard: HardLimits, field: str, lang: str | None
) -> tuple[int, str | None]:
    """Return ``(limit, override_lang)`` falling back to the global ``[hard_limits]`` value."""
    if lang is not None and (ov := hard.languages.get(lang)) is not None:
        val: int | None = getattr(ov, field)
        if val is not None:
            return val, lang
    return int(getattr(hard, field)), None


def _module_limit(hard: HardLimits, exts: Sequence[str]) -> tuple[int, str | None]:
    langs = sorted({lang for ext in exts if (lang := language_of(ext)) is not None})
    if not langs:
        return hard.hard_max_module_lines, None
    candidates = [
        effective_hard_limit(hard, "hard_max_module_lines", lang) for lang in langs
    ]
    return min(candidates, key=lambda pair: (pair[0], pair[1] or ""))


def _extract_function_metrics(m: Measurement) -> dict[str, tuple[int, int]]:
    out = dict(m.function_metrics)
    for ident, ccn in m.counts.get("functions", {}).items():
        if ident not in out:
            out[ident] = (ccn, 0)
    return out


def _extract_module_exts(m: Measurement) -> dict[str, list[str]]:
    return dict(m.module_source_exts)


def _lang_note(lang: str | None) -> str:
    return f" ({lang})" if lang is not None else ""


def hard_limit_findings(cfg: Config, m: Measurement) -> list[Finding]:
    """Return un-overridable FAIL findings for every exceeded ``[hard_limits]`` ceiling."""
    hard = cfg.hard_limits
    findings: list[Finding] = []
    for ident, (ccn, nloc) in sorted(_extract_function_metrics(m).items()):
        lang = language_of(ident.partition("::")[0])
        max_ccn, ccn_lang = effective_hard_limit(hard, "hard_max_cyclomatic", lang)
        if ccn > max_ccn:
            findings.append(
                Finding(
                    HARD_LIMIT_KIND,
                    f"cyclomatic:{ident}",
                    f"cyclomatic {ccn} exceeds hard_max_cyclomatic {max_ccn}{_lang_note(ccn_lang)}; "
                    "un-overridable hard ceiling (cannot accept or bypass)",
                    "fail",
                )
            )
        max_lines, lines_lang = effective_hard_limit(
            hard, "hard_max_function_lines", lang
        )
        if nloc > max_lines:
            findings.append(
                Finding(
                    HARD_LIMIT_KIND,
                    f"function-lines:{ident}",
                    f"{nloc} lines exceeds hard_max_function_lines {max_lines}{_lang_note(lines_lang)}; "
                    "un-overridable hard ceiling (cannot accept or bypass)",
                    "fail",
                )
            )
    mod_exts = _extract_module_exts(m)
    for mod in cfg.modules:
        if mod.name in CHARTERLESS_MODULES:
            continue
        lines = m.module_source_lines.get(mod.name, 0)
        if lines <= 0:
            continue
        max_mod, mod_lang = _module_limit(hard, mod_exts.get(mod.name, ()))
        if lines > max_mod:
            findings.append(
                Finding(
                    HARD_LIMIT_KIND,
                    f"module-lines:{mod.name}",
                    f"{lines} source lines exceeds hard_max_module_lines {max_mod}{_lang_note(mod_lang)}; "
                    "un-overridable hard ceiling (budget_lines cannot bypass)",
                    "fail",
                )
            )
    exc_count = len(cfg.exceptions)
    if exc_count > hard.hard_max_exceptions:
        findings.append(
            Finding(
                HARD_LIMIT_KIND,
                EXCEPTION_SECTION,
                f"{exc_count} [[exception]] entries exceed hard_max_exceptions "
                f"{hard.hard_max_exceptions}; un-overridable hard ceiling (cannot accept or bypass)",
                "fail",
            )
        )
    return findings


def check_accept_hard_limits(
    cfg: Config,
    m: Measurement,
    section: str,
    targets: Sequence[str],
    error_cls: type[Exception],
) -> None:
    """Refuse ``accept`` when a target exceeds an un-overridable ``[hard_limits]`` ceiling."""
    hard = cfg.hard_limits
    if section == HARD_LIMIT_KIND:
        raise error_cls(
            "hard-limit findings are un-overridable ceilings and cannot be accepted"
        )
    if section == EXCEPTION_SECTION and len(cfg.exceptions) > hard.hard_max_exceptions:
        raise error_cls(
            f"cannot accept exceptions: {len(cfg.exceptions)} [[exception]] entries "
            f"exceed hard_max_exceptions ({hard.hard_max_exceptions})"
        )
    if section != "functions":
        return
    metrics: Mapping[str, tuple[int, int]] = _extract_function_metrics(m)
    for ident in targets:
        if ident not in metrics:
            continue
        ccn, nloc = metrics[ident]
        lang = language_of(ident.partition("::")[0])
        max_ccn, ccn_lang = effective_hard_limit(hard, "hard_max_cyclomatic", lang)
        if ccn > max_ccn:
            raise error_cls(
                f"cannot accept {section}/{ident}: cyclomatic {ccn} exceeds "
                f"hard_max_cyclomatic {max_ccn}{_lang_note(ccn_lang)}"
            )
        max_lines, lines_lang = effective_hard_limit(
            hard, "hard_max_function_lines", lang
        )
        if nloc > max_lines:
            raise error_cls(
                f"cannot accept {section}/{ident}: {nloc} lines exceeds "
                f"hard_max_function_lines {max_lines}{_lang_note(lines_lang)}"
            )
