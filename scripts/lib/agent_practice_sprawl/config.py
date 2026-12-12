"""Load and validate a repo's ``agent-practice-sprawl.toml``."""

from __future__ import annotations

import datetime
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.names import CONFIG, PREVIOUS_RELEASES, STATE
from agent_practice_sprawl.reuse.settings import (
    REUSE_TABLES,
    ReuseSettings,
    parse_settings,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.perf_config import PerfBudget

Mode = Literal["observe", "enforce"]
Severity = Literal["fail", "warn"]
SmellSeverity = Literal["fail", "warn", "off"]
Risk = Literal["normal", "security"]

MODES: Final[tuple[Mode, ...]] = ("observe", "enforce")
SEVERITIES: Final[tuple[Severity, ...]] = ("fail", "warn")
SMELL_SEVERITIES: Final[tuple[SmellSeverity, ...]] = ("fail", "warn", "off")
TOP_LEVEL_TABLES: Final[frozenset[str]] = frozenset(
    {
        "growth",
        "module",
        "rejected",
        "boundary",
        "hygiene",
        "sections",
        "smells",
        "graph",
        "plans",
        "architecture",
        "perf",
        "exception",
        "layers",
        "guardrails",
        "hard_limits",
    }
)
LANGUAGE_ALIASES: Final = {
    "py": "python",
    "rs": "rust",
    "ts": "typescript",
    "tsx": "typescript",
    "js": "javascript",
    "jsx": "javascript",
    "sh": "bash",
    "shell": "bash",
    "c++": "cpp",
}
PLANS_KEYS: Final[frozenset[str]] = frozenset({"globs", "new_modules"})
DEFAULT_PLAN_GLOBS: Final[tuple[str, ...]] = ("docs/**/plans/*.md",)
DEFAULT_PLAN_NEW_MODULES: Final = 6
"""How many new modules or packages a plan may add before it needs a reason
and a dated approval line, unless ``[plans] new_modules`` says otherwise."""
GRAPH_KEYS: Final[frozenset[str]] = frozenset({"python_roots", "loose"})
ARCHITECTURE_KEYS: Final[frozenset[str]] = frozenset(
    {"seams", "literal_allowlist", "public_packages"}
)
# The categories rules/capabilities.toml maps imports onto.
CAPABILITIES: Final[tuple[str, ...]] = (
    "subprocess",
    "network",
    "database",
    "ui",
    "llm",
    "crypto",
    "system-bus",
    "browser",
)
# Charter keys the boundary rules read (plan 12); a module setting none keeps
# today's behaviour.
BOUNDARY_KEYS: Final[tuple[str, ...]] = (
    "may_import",
    "public",
    "external",
    "layer",
    "exceptions",
)
CHARTER_KEYS: Final[tuple[str, ...]] = (
    "owns",
    "capabilities",
    "consumers",
    "risk",
    *BOUNDARY_KEYS,
)
CHARTER_EXCEPTION_KEYS: Final = frozenset({"import", "reason", "expires", "from"})
LAYERS_KEYS: Final = frozenset({"order"})
ISO_DATE_LENGTH: Final = len("YYYY-MM-DD")
CRATE_PATH: Final = re.compile(r"crate(::\w+)+")
RISKS: Final[tuple[Risk, ...]] = ("normal", "security")
# Modules that hold no single job: a charter on them is a config error.
CHARTERLESS_MODULES: Final[frozenset[str]] = frozenset({"unassigned", "tests"})
# Consumers may also name the application entry point.
APP_CONSUMER: Final = "app"
DEFAULT_CYCLOMATIC_LIMIT: Final = 15
MIN_REASON_WORDS: Final = 5
EXCEPTION_KEYS: Final = frozenset({"edge", "reason", "since", "expires"})
DEFAULT_WARN_LINES: Final = 800
DEFAULT_TEST_WARN_LINES: Final = 2000
DEFAULT_MODULE_WARN_LINES: Final = 2000
DEFAULT_DUP_MIN_LINES: Final = 12
DEFAULT_MAX_EXPIRY_DAYS: Final = 90
SMELL_SECTION_PREFIX: Final = "smell-"
FULL_SECTION_SUFFIX: Final = "-full"
"""Smell sections are ``smell-<id>`` and ``smell-<id>-full``; ``smells.py``
re-exports these as ``SECTION_PREFIX`` and ``FULL_SUFFIX``."""


class ConfigError(Exception):
    """Raised when agent-practice-sprawl.toml is missing, unreadable or invalid."""


@dataclass(frozen=True)
class Exception_:
    """One charter ``exceptions`` entry: an import kept until ``expires``.

    ``import_`` names the target the way its language does: a dotted Python
    module, a repo-relative path, a ``crate::`` path or a package name.
    ``from_`` is an optional glob narrowing it to some of the module's files.
    """

    import_: str
    reason: str
    expires: datetime.date
    from_: str | None = None


@dataclass(frozen=True)
class Module:
    name: str
    paths: tuple[str, ...]
    budget_lines: int
    reason: str
    owns: str | None = None
    capabilities: tuple[str, ...] | None = None
    consumers: tuple[str, ...] | None = None
    risk: Risk = "normal"
    tests: tuple[str, ...] = ()
    may_import: tuple[str, ...] | None = None
    public: tuple[str, ...] | None = None
    external: tuple[str, ...] | None = None
    layer: str | None = None
    exceptions: tuple[Exception_, ...] = ()


@dataclass(frozen=True)
class Rejected:
    name: str
    paths: tuple[str, ...]
    decision: str


@dataclass(frozen=True)
class Boundary:
    name: str
    command: tuple[str, ...]


@dataclass(frozen=True)
class Hygiene:
    require_files: tuple[str, ...]
    pytest_timeout: bool
    max_unpushed_commits: int | None
    max_root_source_files: int | None = None
    root_source_allow: tuple[str, ...] = ()


@dataclass(frozen=True)
class ImportException:
    """One ``[[exception]]``: a cross-module import kept on purpose (decision 53).

    ``edge`` is the ``edges`` id it matches exactly, ``graph.edge_id``.
    ``expires`` is optional at parse time for observe-mode compatibility and
    enforced by ``guardrails`` in enforce mode.
    """

    edge: str
    reason: str
    since: datetime.date
    expires: datetime.date | None = None


@dataclass(frozen=True)
class Guardrails:
    """The ``[guardrails]`` table: caps and expiry lifetimes."""

    max_exceptions: int = 20
    max_accepted: int = 20
    max_batch_accept: int = 5
    default_expiry_days: int = 90
    max_expiry_days: int = DEFAULT_MAX_EXPIRY_DAYS
    expiring_within_days: int | None = None


@dataclass(frozen=True)
class LanguageHardLimits:
    """Per-language overrides under ``[hard_limits.languages.<lang>]``."""

    hard_max_cyclomatic: int | None = None
    hard_max_function_lines: int | None = None
    hard_max_module_lines: int | None = None


@dataclass(frozen=True)
class HardLimits:
    """Absolute un-overridable fail ceilings under ``[hard_limits]``."""

    hard_max_cyclomatic: int = 30
    hard_max_function_lines: int = 200
    hard_max_module_lines: int = 2500
    hard_max_exceptions: int = 10
    languages: dict[str, LanguageHardLimits] = field(
        default_factory=dict[str, LanguageHardLimits]
    )


@dataclass(frozen=True)
class SmellOverride:
    """One ``[smells.<id>]`` table; ``None`` means the key was not set."""

    severity: SmellSeverity | None = None
    threshold: int | None = None


@dataclass(frozen=True)
class Architecture:
    """The ``[architecture]`` table. ``config_changes`` reports every edit."""

    seams: tuple[str, ...] = ()
    """``path::symbol`` abstractions allowed one implementation."""
    literal_allowlist: tuple[str, ...] = ()
    """Literal values that may repeat across modules."""
    public_packages: tuple[str, ...] = ()
    """Packages whose public API is checked for breaks."""


@dataclass(frozen=True, eq=False)
class Config:
    """Validated settings. Holds a dict, so it is frozen but not hashable."""

    mode: Mode
    source: tuple[str, ...]
    tests: tuple[str, ...]
    modules: tuple[Module, ...]
    cyclomatic_limit: int
    warn_lines: int
    dup_min_lines: int
    rejected: tuple[Rejected, ...]
    boundaries: tuple[Boundary, ...]
    hygiene: Hygiene
    section_severity: dict[str, Severity] = field(default_factory=dict[str, Severity])
    generated: tuple[str, ...] = ()
    vendor: tuple[str, ...] = ()
    test_warn_lines: int = DEFAULT_TEST_WARN_LINES
    """``[growth] test_warn_lines``: a test file above it gets a ``large-file`` warning."""
    module_warn_lines: int = DEFAULT_MODULE_WARN_LINES
    """``[growth] module_warn_lines``: a module above it gets a ``large-module`` warning."""
    base: str | None = None
    """Branch the diff-size check measures from, ``[growth] base``."""
    smells: dict[str, SmellOverride] = field(default_factory=dict[str, SmellOverride])
    python_roots: tuple[str, ...] = ()
    """Extra import roots from ``[graph] python_roots``, repo-relative POSIX
    folders. Each one's child packages are read as top-level packages, on top
    of the packages found under the source globs."""
    loose_python: tuple[str, ...] = ()
    """Globs from ``[graph] loose``: Python files meant to sit outside any
    package, such as hook scripts. They are left out of the
    ``graph-coverage`` count."""
    plan_globs: tuple[str, ...] = DEFAULT_PLAN_GLOBS
    """Globs from ``[plans] globs``: the files ``plan-lint`` treats as plans."""
    plan_new_modules: int = DEFAULT_PLAN_NEW_MODULES
    """``[plans] new_modules``: the plan budget's limit on new modules or packages."""
    architecture: Architecture = Architecture()
    """The ``[architecture]`` table."""
    reuse: ReuseSettings = field(default_factory=ReuseSettings)
    perf: tuple[PerfBudget, ...] = ()
    """The ``[[perf]]`` budgets, run by ``agent-practice-sprawl perf``."""
    exceptions: tuple[ImportException, ...] = ()
    """The ``[[exception]]`` entries: edges ids that are not new."""
    layers: tuple[str, ...] = ()
    """``[layers] order``, the top layer first."""
    guardrails: Guardrails = field(default_factory=Guardrails)
    """The ``[guardrails]`` caps and expiry settings."""
    hard_limits: HardLimits = field(default_factory=HardLimits)
    """The ``[hard_limits]`` absolute ceilings and per-language overrides."""


Table = dict[str, object]


def _table(value: object, where: str) -> Table:
    if not is_object(value):
        raise ConfigError(f"{where} must be a table")
    return value


def _table_list(value: object, where: str) -> list[Table]:
    if not is_list(value):
        raise ConfigError(f"[[{where}]] must be an array of tables")
    return [_table(item, where) for item in value]


def _str(table: Table, key: str, where: str) -> str:
    value = table.get(key)
    if value is None:
        raise ConfigError(f"{where}: missing required key {key}")
    if not isinstance(value, str):
        raise ConfigError(f"{where}: {key} must be a string")
    return value


def _int(table: Table, key: str, where: str, default: int) -> int:
    value = table.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{where}: {key} must be an integer")
    return value


def _strs(
    table: Table, key: str, where: str, default: tuple[str, ...] | None
) -> tuple[str, ...]:
    value = table.get(key)
    if value is None:
        if default is None:
            raise ConfigError(f"{where}: missing required key {key}")
        return default
    if not is_list(value) or not all(isinstance(item, str) for item in value):
        raise ConfigError(f"{where}: {key} must be a list of strings")
    return tuple(str(item) for item in value)


def _opt_strs(table: Table, key: str, where: str) -> tuple[str, ...] | None:
    if key not in table:
        return None
    return _strs(table, key, where, None)


def _risk(table: Table, where: str) -> Risk:
    value = table.get("risk", "normal")
    for risk in RISKS:
        if value == risk:
            return risk
    raise ConfigError(f"{where}: risk must be one of {', '.join(RISKS)}, got {value!r}")


def _layer(table: Table, where: str, layers: Sequence[str]) -> str | None:
    if "layer" not in table:
        return None
    layer = _str(table, "layer", where)
    if layer not in layers:
        known = ", ".join(layers) or "nothing; add [layers] order"
        raise ConfigError(
            f"{where}: unknown layer {layer!r}; [layers] order lists {known}"
        )
    return layer


def _expires(value: object, where: str) -> datetime.date:
    problem = f"{where}: expires must be a YYYY-MM-DD date, got {value!r}"
    if isinstance(value, str) and len(value) == ISO_DATE_LENGTH:
        try:
            value = datetime.date.fromisoformat(value)
        except ValueError as error:
            raise ConfigError(problem) from error
    if not isinstance(value, datetime.date) or isinstance(value, datetime.datetime):
        raise ConfigError(problem)
    return value


def _import_target(target: str, where: str) -> str:
    path = PurePosixPath(target)
    if (
        not target
        or any(char.isspace() for char in target)
        or path.is_absolute()
        or ".." in path.parts
        or (":" in target and not CRATE_PATH.fullmatch(target))
    ):
        raise ConfigError(
            f"{where}: exceptions import {target!r} must be a dotted module, a "
            "repo-relative path, a crate:: path or a package name"
        )
    return target


def _charter_exception(raw: object, where: str) -> Exception_:
    item = _table(raw, f"{where}: each exceptions entry")
    if unknown := sorted(set(item) - CHARTER_EXCEPTION_KEYS):
        raise ConfigError(f"{where}: unknown exceptions key {', '.join(unknown)}")
    target = _import_target(_str(item, "import", where), where)
    reason = _str(item, "reason", where)
    if len(reason.split()) < MIN_REASON_WORDS:
        raise ConfigError(
            f"{where}: the reason for exception {target} needs at least "
            f"{MIN_REASON_WORDS} words"
        )
    return Exception_(
        import_=target,
        reason=reason,
        expires=_expires(item.get("expires"), f"{where}: exception {target}"),
        from_=_str(item, "from", where) if "from" in item else None,
    )


def _charter_exceptions(table: Table, where: str) -> tuple[Exception_, ...]:
    raw = table.get("exceptions", [])
    if not is_list(raw):
        raise ConfigError(f"{where}: exceptions must be a list of inline tables")
    return tuple(_charter_exception(item, where) for item in raw)


def _layers(raw: object) -> tuple[str, ...]:
    table = _table(raw, "[layers]")
    if unknown := sorted(set(table) - LAYERS_KEYS):
        raise ConfigError(f"[layers]: unknown key {', '.join(unknown)}")
    order = _strs(table, "order", "[layers]", ())
    if repeated := sorted({layer for layer in order if order.count(layer) > 1}):
        raise ConfigError(f"[layers]: order repeats {', '.join(map(repr, repeated))}")
    return order


def _base(growth: Table) -> str | None:
    value = growth.get("base")
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ConfigError("[growth]: base must be a non-empty string")
    return value


def _mode(growth: Table) -> Mode:
    value = growth.get("mode", "observe")
    for mode in MODES:
        if value == mode:
            return mode
    raise ConfigError(
        f"[growth]: mode must be one of {', '.join(MODES)}, got {value!r}"
    )


def _named(raw: object, kind: str) -> list[tuple[str, Table]]:
    """Return ``(name, table)`` for each ``[[kind]]`` entry; names must be unique."""
    result: list[tuple[str, Table]] = []
    seen: set[str] = set()
    for item in _table_list(raw, kind):
        name = _str(item, "name", f"[[{kind}]]")
        if name in seen:
            raise ConfigError(f"duplicate {kind} name: {name}")
        seen.add(name)
        result.append((name, item))
    return result


# Table readers that perf_config.py shares.
read_str, read_strs, read_int, read_named = _str, _strs, _int, _named


def _module(name: str, item: Table, layers: Sequence[str]) -> Module:
    where = f"[[module]] {name}"
    if name in CHARTERLESS_MODULES and any(key in item for key in CHARTER_KEYS):
        raise ConfigError(
            f"{where}: the {name} module holds no single job, "
            f"so it takes no charter ({', '.join(CHARTER_KEYS)})"
        )
    if "budget_lines" not in item:
        raise ConfigError(f"{where}: missing required key budget_lines")
    owns = item.get("owns")
    if owns is not None and not isinstance(owns, str):
        raise ConfigError(f"{where}: owns must be a string")
    capabilities = _opt_strs(item, "capabilities", where)
    for capability in capabilities or ():
        if capability not in CAPABILITIES:
            raise ConfigError(
                f"{where}: unknown capability {capability!r}; "
                f"valid names are {', '.join(CAPABILITIES)}"
            )
    return Module(
        name=name,
        paths=_strs(item, "paths", where, None),
        budget_lines=_int(item, "budget_lines", where, 0),
        reason=_str(item, "reason", where),
        owns=owns,
        capabilities=capabilities,
        consumers=_opt_strs(item, "consumers", where),
        risk=_risk(item, where),
        tests=_strs(item, "tests", where, ()),
        may_import=_opt_strs(item, "may_import", where),
        public=_opt_strs(item, "public", where),
        external=_opt_strs(item, "external", where),
        layer=_layer(item, where, layers),
        exceptions=_charter_exceptions(item, where),
    )


def _modules(raw: object, layers: Sequence[str]) -> tuple[Module, ...]:
    modules = [_module(name, item, layers) for name, item in _named(raw, "module")]
    names = {module.name for module in modules}
    for module in modules:
        for consumer in module.consumers or ():
            if consumer not in names | {APP_CONSUMER}:
                raise ConfigError(
                    f"[[module]] {module.name}: consumer {consumer!r} names no "
                    f"configured module (or {APP_CONSUMER})"
                )
        for target in module.may_import or ():
            if target not in names:
                raise ConfigError(
                    f"[[module]] {module.name}: may_import {target!r} names no "
                    "configured module"
                )
    return tuple(modules)


def _rejected(raw: object) -> tuple[Rejected, ...]:
    result: list[Rejected] = []
    for name, item in _named(raw, "rejected"):
        where = f"[[rejected]] {name}"
        result.append(
            Rejected(
                name=name,
                paths=_strs(item, "paths", where, None),
                decision=_str(item, "decision", where),
            )
        )
    return tuple(result)


def _boundaries(raw: object) -> tuple[Boundary, ...]:
    result: list[Boundary] = []
    for name, item in _named(raw, "boundary"):
        where = f"[[boundary]] {name}"
        command = _strs(item, "command", where, None)
        if not command:
            raise ConfigError(f"{where}: command must not be empty")
        result.append(Boundary(name=name, command=command))
    return tuple(result)


def _hygiene(raw: object) -> Hygiene:
    table = _table(raw, "[hygiene]")
    timeout = table.get("pytest_timeout", False)
    if not isinstance(timeout, bool):
        raise ConfigError("[hygiene]: pytest_timeout must be a boolean")
    unpushed: int | None = None
    if "max_unpushed_commits" in table:
        unpushed = _int(table, "max_unpushed_commits", "[hygiene]", 0)
    root_sources: int | None = None
    if "max_root_source_files" in table:
        root_sources = _int(table, "max_root_source_files", "[hygiene]", 0)
    return Hygiene(
        require_files=_strs(table, "require_files", "[hygiene]", ()),
        pytest_timeout=timeout,
        max_unpushed_commits=unpushed,
        max_root_source_files=root_sources,
        root_source_allow=_strs(table, "root_source_allow", "[hygiene]", ()),
    )


def _sections(raw: object) -> dict[str, Severity]:
    result: dict[str, Severity] = {}
    for name, value in _table(raw, "[sections]").items():
        where = f"[sections.{name}]"
        if name == "hard-limit":
            raise ConfigError(f"{where}: hard-limit cannot be overridden")
        if name.startswith(SMELL_SECTION_PREFIX) and name.endswith(FULL_SECTION_SUFFIX):
            base = name.removesuffix(FULL_SECTION_SUFFIX)
            raise ConfigError(
                f"{where}: a -full smell section takes its severity from "
                f"[sections.{base}] or [smells.<id>]"
            )
        severity = _table(value, where).get("severity")
        for allowed in SEVERITIES:
            if severity == allowed:
                result[name] = allowed
                break
        else:
            raise ConfigError(
                f"{where}: severity must be fail or warn, got {severity!r}"
            )
    return result


def _smells(raw: object) -> dict[str, SmellOverride]:
    result: dict[str, SmellOverride] = {}
    for name, value in _table(raw, "[smells]").items():
        where = f"[smells.{name}]"
        table = _table(value, where)
        unknown = sorted(set(table) - {"severity", "threshold"})
        if unknown:
            raise ConfigError(f"{where}: unknown key {', '.join(unknown)}")
        severity: SmellSeverity | None = None
        if "severity" in table:
            for allowed in SMELL_SEVERITIES:
                if table["severity"] == allowed:
                    severity = allowed
                    break
            else:
                raise ConfigError(
                    f"{where}: severity must be fail, warn or off, "
                    f"got {table['severity']!r}"
                )
        threshold = _int(table, "threshold", where, 0) if "threshold" in table else None
        if threshold is not None and threshold < 0:
            raise ConfigError(f"{where}: threshold must not be negative")
        result[name] = SmellOverride(severity=severity, threshold=threshold)
    return result


def _check_keys(table: Table, allowed: set[str] | frozenset[str], where: str) -> None:
    if unknown := sorted(set(table) - allowed):
        raise ConfigError(f"{where}: unknown key {', '.join(unknown)}")


def _graph(raw: object) -> Table:
    table = _table(raw, "[graph]")
    _check_keys(table, GRAPH_KEYS, "[graph]")
    return table


def _plans(raw: object) -> tuple[tuple[str, ...], int]:
    """The ``[plans]`` globs and new-modules limit."""
    table = _table(raw, "[plans]")
    _check_keys(table, PLANS_KEYS, "[plans]")
    limit = _bound_int(table, "new_modules", "[plans]", DEFAULT_PLAN_NEW_MODULES)
    return _strs(table, "globs", "[plans]", DEFAULT_PLAN_GLOBS), limit


def _architecture(raw: object) -> Architecture:
    where = "[architecture]"
    table = _table(raw, where)
    _check_keys(table, ARCHITECTURE_KEYS, where)
    return Architecture(
        seams=_strs(table, "seams", where, ()),
        literal_allowlist=_strs(table, "literal_allowlist", where, ()),
        public_packages=_strs(table, "public_packages", where, ()),
    )


def _bound_int(table: Table, key: str, where: str, default: int, low: int = 0) -> int:
    value = table.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < low:
        raise ConfigError(f"{where}: {key} must be a whole number, {low} or more")
    return value


def _guardrails(raw: object) -> Guardrails:
    where, d = "[guardrails]", Guardrails()
    t = _table(raw, where)
    spec = (
        ("max_exceptions", d.max_exceptions, 0),
        ("max_accepted", d.max_accepted, 0),
        ("max_batch_accept", d.max_batch_accept, 1),
        ("default_expiry_days", d.default_expiry_days, 1),
        ("max_expiry_days", d.max_expiry_days, 1),
    )
    _check_keys(t, {k for k, _, _ in spec} | {"expiring_within_days"}, where)
    vals = [_bound_int(t, k, where, dv, low) for k, dv, low in spec]
    days = None
    if "expiring_within_days" in t:
        days = _bound_int(t, "expiring_within_days", where, 0)
    g = Guardrails(*vals, expiring_within_days=days)
    if g.default_expiry_days > g.max_expiry_days:
        raise ConfigError(
            f"{where}: default_expiry_days ({g.default_expiry_days}) must not exceed max_expiry_days ({g.max_expiry_days})"
        )
    return g


def _hard_limits(raw: object) -> HardLimits:
    where, d = "[hard_limits]", HardLimits()
    t = _table(raw, where)
    lang_keys = (
        "hard_max_cyclomatic",
        "hard_max_function_lines",
        "hard_max_module_lines",
    )
    _check_keys(t, {*lang_keys, "hard_max_exceptions", "languages"}, where)
    langs: dict[str, LanguageHardLimits] = {}
    for raw_lang, raw_ov in _table(
        t.get("languages", {}), f"{where}.languages"
    ).items():
        lang = LANGUAGE_ALIASES.get(raw_lang.strip().lower(), raw_lang.strip().lower())
        if not lang or lang in langs:
            msg = (
                "language name must not be empty"
                if not lang
                else f"duplicate language {lang!r}"
            )
            raise ConfigError(f"{where}.languages: {msg}")
        sub = f"{where}.languages.{raw_lang}"
        ov = _table(raw_ov, sub)
        _check_keys(ov, set(lang_keys), sub)
        langs[lang] = LanguageHardLimits(
            *(_bound_int(ov, k, sub, 1, 1) if k in ov else None for k in lang_keys)
        )
    spec = (
        ("hard_max_cyclomatic", d.hard_max_cyclomatic, 1),
        ("hard_max_function_lines", d.hard_max_function_lines, 1),
        ("hard_max_module_lines", d.hard_max_module_lines, 1),
        ("hard_max_exceptions", d.hard_max_exceptions, 0),
    )
    h_vals = [_bound_int(t, k, where, dv, low) for k, dv, low in spec]
    return HardLimits(h_vals[0], h_vals[1], h_vals[2], h_vals[3], langs)


def _exception(item: Table) -> ImportException:
    where = "[[exception]]"
    if unknown := sorted(set(item) - EXCEPTION_KEYS):
        raise ConfigError(f"{where}: unknown key {', '.join(unknown)}")
    edge, reason = _str(item, "edge", where), _str(item, "reason", where)
    since = item.get("since")
    if not isinstance(since, datetime.date) or isinstance(since, datetime.datetime):
        raise ConfigError(f"{where} {edge}: since must be a date, such as 2026-11-24")
    if len(reason.split()) < MIN_REASON_WORDS:
        raise ConfigError(
            f"{where} {edge}: reason needs at least {MIN_REASON_WORDS} words"
        )
    expires: datetime.date | None = None
    if "expires" in item:
        expires = _expires(item["expires"], f"{where} {edge}")
        if expires < since:
            raise ConfigError(
                f"{where} {edge}: expires ({expires.isoformat()}) must be on or after "
                f"since ({since.isoformat()})"
            )
    return ImportException(edge, reason, since, expires)


def _exceptions(raw: object) -> tuple[ImportException, ...]:
    found = [_exception(item) for item in _table_list(raw, "exception")]
    edges = [item.edge for item in found]
    if repeated := sorted({edge for edge in edges if edges.count(edge) > 1}):
        raise ConfigError(f"duplicate exception edge: {', '.join(repeated)}")
    return tuple(found)


def _python_roots(table: Table) -> tuple[str, ...]:
    """Return ``[graph] python_roots`` as normalized repo-relative folders."""
    roots: list[str] = []
    for value in _strs(table, "python_roots", "[graph]", ()):
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or not value.strip():
            raise ConfigError(
                f"[graph]: python_roots entry {value!r} must be a folder "
                "inside the repo, relative to its root"
            )
        roots.append(path.as_posix())
    return tuple(dict.fromkeys(roots))


def previous_config_message(root: Path) -> str | None:
    """Say how to rename an earlier release's config, if ``root`` has one and no current config."""
    if (root / CONFIG).is_file():
        return None
    for config, state in PREVIOUS_RELEASES:
        if (root / config).is_file():
            return (
                f"{config} in {root} is an earlier release's config; rename it to {CONFIG} "
                f"and {state} to {STATE}, as docs/cut-over.md describes. "
                "Do not run init: it would replace the configured limits"
            )
    return None


def load_config(root: Path) -> Config:
    """Read and validate ``root / "agent-practice-sprawl.toml"``."""
    if (message := previous_config_message(root)) is not None:
        raise ConfigError(message)
    path = root / CONFIG
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ConfigError(f"cannot read {path.name} at {path}: {error}") from error
    return parse_config(text)


def parse_config(text: str) -> Config:
    """Return validated settings from agent-practice-sprawl.toml text."""
    try:
        data: Table = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(
            f"agent-practice-sprawl.toml is not valid TOML: {error}"
        ) from error
    from agent_practice_sprawl.perf_config import parse_perf

    unknown = sorted(set(data) - TOP_LEVEL_TABLES - REUSE_TABLES)
    if unknown:
        raise ConfigError(
            f"agent-practice-sprawl.toml: unknown table {', '.join(unknown)}"
        )
    growth = _table(data.get("growth", {}), "[growth]")
    graph = _graph(data.get("graph", {}))
    layers = _layers(data.get("layers", {}))
    plan_globs, plan_new_modules = _plans(data.get("plans", {}))
    return Config(
        mode=_mode(growth),
        source=_strs(growth, "source", "[growth]", ("**",)),
        tests=_strs(growth, "tests", "[growth]", ()),
        modules=_modules(data.get("module", []), layers),
        cyclomatic_limit=_int(
            growth, "cyclomatic_limit", "[growth]", DEFAULT_CYCLOMATIC_LIMIT
        ),
        warn_lines=_int(growth, "warn_lines", "[growth]", DEFAULT_WARN_LINES),
        dup_min_lines=_int(growth, "dup_min_lines", "[growth]", DEFAULT_DUP_MIN_LINES),
        rejected=_rejected(data.get("rejected", [])),
        boundaries=_boundaries(data.get("boundary", [])),
        hygiene=_hygiene(data.get("hygiene", {})),
        section_severity=_sections(data.get("sections", {})),
        generated=_strs(growth, "generated", "[growth]", ()),
        vendor=_strs(growth, "vendor", "[growth]", ()),
        test_warn_lines=_int(
            growth, "test_warn_lines", "[growth]", DEFAULT_TEST_WARN_LINES
        ),
        module_warn_lines=_int(
            growth, "module_warn_lines", "[growth]", DEFAULT_MODULE_WARN_LINES
        ),
        base=_base(growth),
        smells=_smells(data.get("smells", {})),
        python_roots=_python_roots(graph),
        loose_python=_strs(graph, "loose", "[graph]", ()),
        plan_globs=plan_globs,
        plan_new_modules=plan_new_modules,
        architecture=_architecture(data.get("architecture", {})),
        reuse=parse_settings(data, ConfigError),
        perf=parse_perf(data.get("perf", [])),
        exceptions=_exceptions(data.get("exception", [])),
        layers=layers,
        guardrails=_guardrails(data.get("guardrails", {})),
        hard_limits=_hard_limits(data.get("hard_limits", {})),
    )
