"""Read the severities, smell overrides, guardrails, hard limits, exceptions and hygiene rules."""

from __future__ import annotations

import datetime
from typing import Final

from agent_practice_sprawl.config.model import (
    DEFAULT_MAX_FILES_PER_DIR,
    LANGUAGE_ALIASES,
    MIN_REASON_WORDS,
    Guardrails,
    HardLimits,
    Hygiene,
    ImportException,
    LanguageHardLimits,
    Severity,
    SmellOverride,
    SmellSeverity,
)
from agent_practice_sprawl.config.values import (
    Table,
    check_keys,
    read_bound_int,
    read_choice,
    read_expires,
    read_int,
    read_str,
    read_strs,
    read_table,
    read_tables,
)
from agent_practice_sprawl.sidecar import ConfigError

SEVERITIES: Final[tuple[Severity, ...]] = ("fail", "warn")
SMELL_SEVERITIES: Final[tuple[SmellSeverity, ...]] = ("fail", "warn", "off")
EXCEPTION_KEYS: Final = frozenset({"edge", "reason", "since", "expires"})
SMELL_SECTION_PREFIX: Final = "smell-"
FULL_SECTION_SUFFIX: Final = "-full"


def parse_hygiene(raw: object) -> Hygiene:
    table = read_table(raw, "[hygiene]")
    timeout = table.get("pytest_timeout", False)
    if not isinstance(timeout, bool):
        raise ConfigError("[hygiene]: pytest_timeout must be a boolean")
    unpushed = read_int(table, "max_unpushed_commits", "[hygiene]", 0) if "max_unpushed_commits" in table else None  # fmt: skip
    root_src = read_int(table, "max_root_source_files", "[hygiene]", 0) if "max_root_source_files" in table else None  # fmt: skip
    max_files = read_int(
        table, "max_files_per_dir", "[hygiene]", DEFAULT_MAX_FILES_PER_DIR
    )
    if max_files < 0:
        raise ConfigError("[hygiene]: max_files_per_dir must be >= 0")
    return Hygiene(
        read_strs(table, "require_files", "[hygiene]", ()), timeout, unpushed,
        root_src, read_strs(table, "root_source_allow", "[hygiene]", ()),
        max_files, read_strs(table, "allowed_top_dirs", "[hygiene]", ()),
    )  # fmt: skip


def parse_sections(raw: object) -> dict[str, Severity]:
    result: dict[str, Severity] = {}
    for name, value in read_table(raw, "[sections]").items():
        where = f"[sections.{name}]"
        if name == "hard-limit":
            raise ConfigError(f"{where}: hard-limit cannot be overridden")
        if name.startswith(SMELL_SECTION_PREFIX) and name.endswith(FULL_SECTION_SUFFIX):
            base = name.removesuffix(FULL_SECTION_SUFFIX)
            raise ConfigError(
                f"{where}: a -full smell section takes its severity from [sections.{base}] or [smells.<id>]"
            )
        result[name] = read_choice(read_table(value, where).get("severity"), SEVERITIES, f"{where}: severity must be fail or warn")  # fmt: skip
    return result


def _smell_override(value: object, where: str) -> SmellOverride:
    table = read_table(value, where)
    check_keys(table, {"severity", "threshold"}, where)
    severity: SmellSeverity | None = None
    if "severity" in table:
        severity = read_choice(table["severity"], SMELL_SEVERITIES, f"{where}: severity must be fail, warn or off")  # fmt: skip
    threshold = read_int(table, "threshold", where, 0) if "threshold" in table else None
    if threshold is not None and threshold < 0:
        raise ConfigError(f"{where}: threshold must not be negative")
    return SmellOverride(severity=severity, threshold=threshold)


def parse_smells(raw: object) -> dict[str, SmellOverride]:
    return {
        name: _smell_override(value, f"[smells.{name}]")
        for name, value in read_table(raw, "[smells]").items()
    }


def parse_guardrails(raw: object) -> Guardrails:
    where, d = "[guardrails]", Guardrails()
    t = read_table(raw, where)
    spec = (
        ("max_exceptions", d.max_exceptions, 0), ("max_accepted", d.max_accepted, 0),
        ("max_batch_accept", d.max_batch_accept, 1),
        ("default_expiry_days", d.default_expiry_days, 1), ("max_expiry_days", d.max_expiry_days, 1),
    )  # fmt: skip
    check_keys(t, {k for k, _, _ in spec} | {"expiring_within_days"}, where)
    vals = [read_bound_int(t, k, where, dv, low) for k, dv, low in spec]
    days = read_bound_int(t, "expiring_within_days", where, 0) if "expiring_within_days" in t else None  # fmt: skip
    g = Guardrails(*vals, expiring_within_days=days)
    if g.default_expiry_days > g.max_expiry_days:
        raise ConfigError(f"{where}: default_expiry_days ({g.default_expiry_days}) must not exceed max_expiry_days ({g.max_expiry_days})")  # fmt: skip
    return g


def parse_hard_limits(raw: object) -> HardLimits:
    where, d = "[hard_limits]", HardLimits()
    t = read_table(raw, where)
    lang_keys = ("hard_max_cyclomatic", "hard_max_function_lines", "hard_max_module_lines")  # fmt: skip
    check_keys(t, {*lang_keys, "hard_max_exceptions", "languages"}, where)
    langs: dict[str, LanguageHardLimits] = {}
    for raw_lang, raw_ov in read_table(t.get("languages", {}), f"{where}.languages").items():  # fmt: skip
        lang = LANGUAGE_ALIASES.get(raw_lang.strip().lower(), raw_lang.strip().lower())
        if not lang or lang in langs:
            msg = "language name must not be empty" if not lang else f"duplicate language {lang!r}"  # fmt: skip
            raise ConfigError(f"{where}.languages: {msg}")
        sub = f"{where}.languages.{raw_lang}"
        ov = read_table(raw_ov, sub)
        check_keys(ov, set(lang_keys), sub)
        langs[lang] = LanguageHardLimits(*(read_bound_int(ov, k, sub, 1, 1) if k in ov else None for k in lang_keys))  # fmt: skip
    spec = (
        ("hard_max_cyclomatic", d.hard_max_cyclomatic, 1),
        ("hard_max_function_lines", d.hard_max_function_lines, 1),
        ("hard_max_module_lines", d.hard_max_module_lines, 1),
        ("hard_max_exceptions", d.hard_max_exceptions, 0),
    )
    h_vals = [read_bound_int(t, k, where, dv, low) for k, dv, low in spec]
    return HardLimits(h_vals[0], h_vals[1], h_vals[2], h_vals[3], langs)


def _parse_exception(item: Table) -> ImportException:
    where = "[[exception]]"
    check_keys(item, EXCEPTION_KEYS, where)
    edge, reason = read_str(item, "edge", where), read_str(item, "reason", where)
    since = item.get("since")
    if not isinstance(since, datetime.date) or isinstance(since, datetime.datetime):
        raise ConfigError(f"{where} {edge}: since must be a date, such as 2026-11-24")
    if len(reason.split()) < MIN_REASON_WORDS:
        raise ConfigError(f"{where} {edge}: reason needs at least {MIN_REASON_WORDS} words")  # fmt: skip
    expires: datetime.date | None = None
    if "expires" in item:
        expires = read_expires(item["expires"], f"{where} {edge}")
        if expires < since:
            raise ConfigError(f"{where} {edge}: expires ({expires.isoformat()}) must be on or after since ({since.isoformat()})")  # fmt: skip
    return ImportException(edge, reason, since, expires)


def parse_exceptions(raw: object) -> tuple[ImportException, ...]:
    found = [_parse_exception(item) for item in read_tables(raw, "exception")]
    edges = [item.edge for item in found]
    if repeated := sorted({edge for edge in edges if edges.count(edge) > 1}):
        raise ConfigError(f"duplicate exception edge: {', '.join(repeated)}")
    return tuple(found)
