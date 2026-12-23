"""Load and validate a repo's ``agent-practice-sprawl.toml``."""

from __future__ import annotations

import datetime
import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.names import CONFIG, PREVIOUS_RELEASES, STATE
from agent_practice_sprawl.reuse_config import (
    REUSE_TABLES,
    ReuseSettings,
    parse_settings,
)
from agent_practice_sprawl.root import ConfigError as ConfigError
from agent_practice_sprawl.root import Target as Target
from agent_practice_sprawl.root import resolve_target as resolve_target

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
        "growth", "module", "rejected", "boundary", "hygiene", "sections", "smells",
        "graph", "plans", "architecture", "perf", "exception", "layers",
        "guardrails", "hard_limits", "privacy", "writes", "contracts", "adr_trace", "modshape",
    }
)  # fmt: skip
LANGUAGE_ALIASES: Final = {
    "py": "python", "rs": "rust", "ts": "typescript", "tsx": "typescript",
    "js": "javascript", "jsx": "javascript", "sh": "bash", "shell": "bash", "c++": "cpp",
}  # fmt: skip
PLANS_KEYS: Final[frozenset[str]] = frozenset(
    {"globs", "new_modules", "reconcile_tolerance"}
)
DEFAULT_PLAN_GLOBS: Final[tuple[str, ...]] = ("docs/**/plans/*.md",)
DEFAULT_PLAN_NEW_MODULES: Final = 6
DEFAULT_RECONCILE_TOLERANCE: Final = 0.25
GRAPH_KEYS: Final = frozenset({"python_roots", "loose", "timeout_seconds", "cpp_include_dirs", "cpp_compile_commands"})  # fmt: skip
PRIVACY_KEYS: Final = frozenset({"private_prefixes", "private_namespaces"})
DEFAULT_PRIVATE_PREFIXES: Final[tuple[str, ...]] = ("_",)
DEFAULT_PRIVATE_NAMESPACES: Final[tuple[str, ...]] = ("detail", "internal")
CYCLE_ALLOWANCE_KEYS: Final = frozenset({"module", "reason"})
# subprocess can convert seconds to signed 32-bit milliseconds for poll().
MAX_GRAPH_TIMEOUT_SECONDS: Final = (2**31 - 1) // 1000
ARCHITECTURE_KEYS: Final[frozenset[str]] = frozenset({"seams", "literal_allowlist", "public_packages"})  # fmt: skip
# The categories rules/capabilities.toml maps imports onto.
CAPABILITIES: Final[tuple[str, ...]] = (
    "subprocess", "network", "database", "ui", "llm", "crypto", "system-bus", "browser",
)  # fmt: skip
# Charter keys the boundary rules read (plan 12); a module setting none keeps today's behaviour.
BOUNDARY_KEYS: Final[tuple[str, ...]] = ("may_import", "public", "external", "layer", "exceptions")  # fmt: skip
BOUNDARY_EDGE_SECTIONS: Final = frozenset({"boundary-edges", "boundary-edges-full"})
RESIDUAL_PREFIX: Final = "residual:"
CHARTER_KEYS: Final[tuple[str, ...]] = ("owns", "owns_writes", "capabilities", "consumers", "risk", "cycles_allowed", "max_fan_in", "max_fan_out", "entry", "parent", *BOUNDARY_KEYS)  # fmt: skip
# Write kinds an owns_writes entry may name; attr is implied, never written.
WRITE_KINDS: Final[tuple[str, ...]] = ("fs", "env", "sql")
WRITES_KEYS: Final = frozenset({"sql_calls", "ignore_targets"})
CONTRACTS_KEYS: Final = frozenset({"ts_packages", "cpp_libraries", "rust_required", "generated", "generated_timeout", "schema_sources"})  # fmt: skip
CPP_LIBRARY_KEYS: Final = frozenset({"name", "lib", "headers"})
GENERATOR_KEYS: Final = frozenset({"name", "command", "outputs", "inputs", "tier"})
SCHEMA_SOURCE_KEYS: Final = frozenset({"shape", "source", "generated", "hand_kept"})
GENERATOR_TIERS: Final = ("fast", "full")
SCHEMA_LANGUAGES: Final = ("rust", "python", "ts")
DEFAULT_GENERATED_TIMEOUT: Final = 120
MODSHAPE_KEYS: Final = frozenset({"max_fan_in", "max_fan_out", "min_depth", "max_forwarding", "min_lines", "min_cohesion"})  # fmt: skip
ADR_TRACE_KEYS: Final = frozenset({"since", "rule_dirs"})
DEFAULT_RULE_DIRS: Final[tuple[str, ...]] = ("rules",)
DEFAULT_SQL_CALLS: Final[tuple[str, ...]] = ("execute", "executemany", "executescript", "exec", "query", "run")  # fmt: skip
ENV_CLAIM: Final = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\*?|\*")
SQL_CLAIM: Final = re.compile(r"[A-Za-z_][\w.]*")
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
DEFAULT_FOLDER_WARN_FILES: Final = 20
DEFAULT_TEST_FOLDER_WARN_FILES: Final = 40
DEFAULT_DUP_MIN_LINES: Final = 12
DEFAULT_MAX_EXPIRY_DAYS: Final = 90
SMELL_SECTION_PREFIX: Final = "smell-"
FULL_SECTION_SUFFIX: Final = "-full"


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
class CycleAllowance:
    """One charter ``cycles_allowed`` entry: a module this one may share a cycle with."""

    module: str
    reason: str


@dataclass(frozen=True)
class Privacy:
    """The ``[privacy]`` markers of a private symbol."""

    private_prefixes: tuple[str, ...] = DEFAULT_PRIVATE_PREFIXES
    private_namespaces: tuple[str, ...] = DEFAULT_PRIVATE_NAMESPACES


@dataclass(frozen=True)
class Module:
    name: str
    paths: tuple[str, ...]
    budget_lines: int
    reason: str
    owns: str | None = None
    owns_writes: tuple[str, ...] = ()
    """``kind:target`` claims or bare kinds; see ``_write_claim``."""
    capabilities: tuple[str, ...] | None = None
    consumers: tuple[str, ...] | None = None
    risk: Risk = "normal"
    tests: tuple[str, ...] = ()
    may_import: tuple[str, ...] | None = None
    public: tuple[str, ...] | None = None
    external: tuple[str, ...] | None = None
    layer: str | None = None
    parent: str | None = None
    exceptions: tuple[Exception_, ...] = ()
    cycles_allowed: tuple[CycleAllowance, ...] = ()
    max_fan_in: int | None = None
    max_fan_out: int | None = None
    entry: bool = False


@dataclass(frozen=True)
class Rejected:
    name: str
    paths: tuple[str, ...]
    decision: str


@dataclass(frozen=True)
class Boundary:
    name: str
    command: tuple[str, ...]


DEFAULT_MAX_FILES_PER_DIR: Final = 25


@dataclass(frozen=True)
class Hygiene:
    require_files: tuple[str, ...]
    pytest_timeout: bool
    max_unpushed_commits: int | None
    max_root_source_files: int | None = None
    root_source_allow: tuple[str, ...] = ()
    max_files_per_dir: int = DEFAULT_MAX_FILES_PER_DIR
    allowed_top_dirs: tuple[str, ...] = ()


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


@dataclass(frozen=True)
class WriteSettings:
    """The ``[writes]`` table."""

    sql_calls: tuple[str, ...] = DEFAULT_SQL_CALLS
    """Call names whose first string argument is read as SQL."""
    ignore_targets: tuple[str, ...] = ()
    """``fs:`` globs no module owns, never reported by write-ownership."""


@dataclass(frozen=True)
class CppLibrary:
    """One ``[[contracts.cpp_libraries]]`` entry: a built shared library and its headers."""

    name: str
    lib: str
    headers: tuple[str, ...]


@dataclass(frozen=True)
class Generator:
    """One ``[contracts] generated`` entry: a command and the files it writes."""

    name: str
    command: tuple[str, ...]
    outputs: tuple[str, ...]
    inputs: tuple[str, ...] = ()
    tier: str = "fast"


@dataclass(frozen=True)
class SchemaSource:
    """One ``[contracts] schema_sources`` entry: which language owns a shape."""

    shape: str
    source: str
    generated: tuple[str, ...] = ()
    hand_kept: tuple[str, ...] = ()


@dataclass(frozen=True)
class Contracts:
    """The ``[contracts]`` table: public interfaces whose drift is checked."""

    ts_packages: tuple[str, ...] = ()
    cpp_libraries: tuple[CppLibrary, ...] = ()
    rust_required: tuple[str, ...] = ()
    generated: tuple[Generator, ...] = ()
    generated_timeout: int = DEFAULT_GENERATED_TIMEOUT
    schema_sources: tuple[SchemaSource, ...] = ()


@dataclass(frozen=True)
class AdrTrace:
    """The ``[adr_trace]`` table. ``since=None`` means no date was recorded."""

    since: datetime.date | None = None
    rule_dirs: tuple[str, ...] = DEFAULT_RULE_DIRS


@dataclass(frozen=True)
class Modshape:
    """The ``[modshape]`` table: default limits for module shape checks."""

    max_fan_in: int = 12
    max_fan_out: int = 8
    min_depth: int = 15
    max_forwarding: float = 0.5
    min_lines: int = 80
    min_cohesion: float = 0.5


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
    module_warn_lines: int = DEFAULT_MODULE_WARN_LINES
    module_decision_limit: int | None = None
    base: str | None = None
    smells: dict[str, SmellOverride] = field(default_factory=dict[str, SmellOverride])
    python_roots: tuple[str, ...] = ()
    loose_python: tuple[str, ...] = ()
    plan_globs: tuple[str, ...] = DEFAULT_PLAN_GLOBS
    plan_new_modules: int = DEFAULT_PLAN_NEW_MODULES
    reconcile_tolerance: float = DEFAULT_RECONCILE_TOLERANCE
    architecture: Architecture = Architecture()
    reuse: ReuseSettings = field(default_factory=ReuseSettings)
    perf: tuple[PerfBudget, ...] = ()
    exceptions: tuple[ImportException, ...] = ()
    layers: tuple[str, ...] = ()
    untested: tuple[str, ...] = ()
    guardrails: Guardrails = field(default_factory=Guardrails)
    hard_limits: HardLimits = field(default_factory=HardLimits)
    graph_timeout_seconds: int | None = None
    cpp_include_dirs: tuple[str, ...] = ()
    cpp_compile_commands: str | None = None
    privacy: Privacy = Privacy()
    writes: WriteSettings = WriteSettings()
    contracts: Contracts = Contracts()
    adr_trace: AdrTrace = AdrTrace()
    modshape: Modshape = Modshape()
    folder_warn_files: int = DEFAULT_FOLDER_WARN_FILES
    test_folder_warn_files: int = DEFAULT_TEST_FOLDER_WARN_FILES


Table = dict[str, object]


def layer_allows(cfg: Config, importer: Module, target: Module) -> bool:
    """Whether an import stays in the same layer or goes down."""
    mine, theirs = importer.layer, target.layer
    return (
        mine is None
        or theirs is None
        or cfg.layers.index(theirs) >= cfg.layers.index(mine)
    )


def declares_public_import(cfg: Config, importer: Module, target: Module) -> bool:
    """Whether the two charters can exempt a crossing into a public file."""
    return (
        importer.name != target.name
        and importer.name not in CHARTERLESS_MODULES
        and target.name not in CHARTERLESS_MODULES
        and target.name in (importer.may_import or ())
        and importer.name in (target.consumers or ())
        and bool(target.public)
        and layer_allows(cfg, importer, target)
    )


def residual_pair_id(source: str, target: str) -> str:
    """Encode a pair without the arrow every legacy aggregate ID contains."""
    pair = json.dumps((source, target)).replace(">", r"\u003e")
    return f"{RESIDUAL_PREFIX}{pair}"


def is_residual_pair(section: str, ident: str) -> bool:
    return (
        section in BOUNDARY_EDGE_SECTIONS
        and ident.startswith(RESIDUAL_PREFIX)
        and "->" not in ident
    )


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


def _pick[T](value: object, allowed: tuple[T, ...], message: str) -> T:
    for item in allowed:
        if value == item:
            return item
    raise ConfigError(f"{message}, got {value!r}")


def _risk(table: Table, where: str) -> Risk:
    return _pick(table.get("risk", "normal"), RISKS, f"{where}: risk must be one of {', '.join(RISKS)}")  # fmt: skip


def _parent(table: Table, where: str) -> str | None:
    if "parent" not in table:
        return None
    value = table["parent"]
    if not isinstance(value, str):
        raise ConfigError(f"{where}: parent must be a string")
    return value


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
        not target or any(ch.isspace() for ch in target) or path.is_absolute()
        or ".." in path.parts or (":" in target and not CRATE_PATH.fullmatch(target))
    ):  # fmt: skip
        raise ConfigError(
            f"{where}: exceptions import {target!r} must be a dotted module, a repo-relative path, a crate:: path or a package name"
        )
    return target


def _charter_exception(raw: object, where: str) -> Exception_:
    item = _table(raw, f"{where}: each exceptions entry")
    if unknown := sorted(set(item) - CHARTER_EXCEPTION_KEYS):
        raise ConfigError(f"{where}: unknown exceptions key {', '.join(unknown)}")
    target, reason = _import_target(_str(item, "import", where), where), _str(item, "reason", where)  # fmt: skip
    if len(reason.split()) < MIN_REASON_WORDS:
        raise ConfigError(f"{where}: the reason for exception {target} needs at least {MIN_REASON_WORDS} words")  # fmt: skip
    return Exception_(
        import_=target, reason=reason,
        expires=_expires(item.get("expires"), f"{where}: exception {target}"),
        from_=_str(item, "from", where) if "from" in item else None,
    )  # fmt: skip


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
    return _pick(growth.get("mode", "observe"), MODES, f"[growth]: mode must be one of {', '.join(MODES)}")  # fmt: skip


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


def _cycles_allowed(table: Table, where: str) -> tuple[CycleAllowance, ...]:
    raw = table.get("cycles_allowed", [])
    if not is_list(raw):
        raise ConfigError(f"{where}: cycles_allowed must be a list of inline tables")
    result: list[CycleAllowance] = []
    for value in raw:
        item = _table(value, f"{where}: each cycles_allowed entry")
        _check_keys(item, CYCLE_ALLOWANCE_KEYS, f"{where}: cycles_allowed")
        other, reason = _str(item, "module", where), _str(item, "reason", where)
        if len(reason.split()) < MIN_REASON_WORDS:
            raise ConfigError(f"{where}: the reason for cycles_allowed {other} needs at least {MIN_REASON_WORDS} words")  # fmt: skip
        result.append(CycleAllowance(other, reason))
    return tuple(result)


def _module(name: str, item: Table, layers: Sequence[str]) -> Module:
    where = f"[[module]] {name}"
    if name in CHARTERLESS_MODULES and any(key in item for key in CHARTER_KEYS):
        raise ConfigError(f"{where}: the {name} module holds no single job, so it takes no charter ({', '.join(CHARTER_KEYS)})")  # fmt: skip
    if "budget_lines" not in item:
        raise ConfigError(f"{where}: missing required key budget_lines")
    owns = item.get("owns")
    if owns is not None and not isinstance(owns, str):
        raise ConfigError(f"{where}: owns must be a string")
    capabilities = _opt_strs(item, "capabilities", where)
    for capability in capabilities or ():
        if capability not in CAPABILITIES:
            raise ConfigError(f"{where}: unknown capability {capability!r}; valid names are {', '.join(CAPABILITIES)}")  # fmt: skip
    owns_writes = _strs(item, "owns_writes", where, ())
    for entry in owns_writes:
        _write_claim(entry, f"{where}: owns_writes")
    return Module(
        name=name, paths=_strs(item, "paths", where, None),
        budget_lines=_int(item, "budget_lines", where, 0), reason=_str(item, "reason", where),
        owns=owns, owns_writes=owns_writes, capabilities=capabilities, consumers=_opt_strs(item, "consumers", where),
        risk=_risk(item, where), tests=_strs(item, "tests", where, ()),
        may_import=_opt_strs(item, "may_import", where), public=_opt_strs(item, "public", where),
        external=_opt_strs(item, "external", where), layer=_layer(item, where, layers),
        parent=_parent(item, where),
        exceptions=_charter_exceptions(item, where), cycles_allowed=_cycles_allowed(item, where),
        max_fan_in=_opt_limit(item, "max_fan_in", where), max_fan_out=_opt_limit(item, "max_fan_out", where),
        entry=_bool(item, "entry", where),
    )  # fmt: skip


def _write_claim(entry: str, where: str) -> None:
    """Reject an ``owns_writes`` or ``ignore_targets`` entry that is not a valid claim."""
    kind, sep, target = entry.partition(":")
    if kind not in WRITE_KINDS:
        raise ConfigError(f"{where} entry {entry!r} must start with one of {', '.join(WRITE_KINDS)}")  # fmt: skip
    if not sep:
        return
    path = PurePosixPath(target)
    valid = {
        "fs": bool(target.strip())
        and not path.is_absolute()
        and ".." not in path.parts,
        "env": ENV_CLAIM.fullmatch(target) is not None,
        "sql": SQL_CLAIM.fullmatch(target) is not None,
    }[kind]
    if not valid:
        raise ConfigError(f"{where} entry {entry!r} has no valid {kind} target")


def _unique_claims(modules: Sequence[Module]) -> None:
    owners: dict[str, list[str]] = {}
    for module in modules:
        for entry in dict.fromkeys(module.owns_writes):
            if ":" in entry:
                owners.setdefault(entry, []).append(module.name)
    for entry, names in owners.items():
        if len(names) > 1:
            raise ConfigError(f"owns_writes entry {entry!r} is claimed by more than one module: {', '.join(names)}")  # fmt: skip


def _writes(raw: object) -> WriteSettings:
    where = "[writes]"
    table = _table(raw, where)
    _check_keys(table, WRITES_KEYS, where)
    ignore = _strs(table, "ignore_targets", where, ())
    for entry in ignore:
        if not entry.startswith("fs:"):
            raise ConfigError(
                f"{where}: ignore_targets entry {entry!r} must be an fs: glob"
            )
        _write_claim(entry, f"{where}: ignore_targets")
    return WriteSettings(_strs(table, "sql_calls", where, DEFAULT_SQL_CALLS), ignore)


def _contracts(raw: object) -> Contracts:
    where = "[contracts]"
    table = _table(raw, where)
    _check_keys(table, CONTRACTS_KEYS, where)
    libraries: list[CppLibrary] = []
    for item in _table_list(table.get("cpp_libraries", []), "contracts.cpp_libraries"):
        sub = f"{where} cpp_libraries"
        _check_keys(item, CPP_LIBRARY_KEYS, sub)
        name = _str(item, "name", sub)
        libraries.append(CppLibrary(name, _str(item, "lib", f"{sub} {name}"), _strs(item, "headers", f"{sub} {name}", None)))  # fmt: skip
    timeout = _int(table, "generated_timeout", where, DEFAULT_GENERATED_TIMEOUT)
    if timeout <= 0:
        raise ConfigError(f"{where}: generated_timeout must be a positive integer")
    return Contracts(
        _strs(table, "ts_packages", where, ()), tuple(libraries), _strs(table, "rust_required", where, ()),
        _generators(table.get("generated", [])), timeout, _schema_sources(table.get("schema_sources", [])),
    )  # fmt: skip


def _nonempty(table: Table, key: str, where: str) -> tuple[str, ...]:
    values = _strs(table, key, where, None)
    if not values:
        raise ConfigError(f"{where}: {key} must not be empty")
    return values


def _generators(raw: object) -> tuple[Generator, ...]:
    generators: dict[str, Generator] = {}
    for item in _table_list(raw, "contracts.generated"):
        _check_keys(item, GENERATOR_KEYS, "[contracts] generated")
        name = _str(item, "name", "[contracts] generated")
        where = f"[contracts] generated {name}"
        if name in generators:
            raise ConfigError(f"[contracts] generated: duplicate generator {name}")
        tier = _pick(item.get("tier", "fast"), GENERATOR_TIERS, f"{where}: tier must be one of {', '.join(GENERATOR_TIERS)}")  # fmt: skip
        generators[name] = Generator(name, _nonempty(item, "command", where), _nonempty(item, "outputs", where), _strs(item, "inputs", where, ()), tier)  # fmt: skip
    return tuple(generators.values())


def _schema_sources(raw: object) -> tuple[SchemaSource, ...]:
    sources: dict[str, SchemaSource] = {}
    for item in _table_list(raw, "contracts.schema_sources"):
        _check_keys(item, SCHEMA_SOURCE_KEYS, "[contracts] schema_sources")
        shape = _str(item, "shape", "[contracts] schema_sources")
        where = f"[contracts] schema_sources {shape}"
        if shape in sources:
            raise ConfigError(f"[contracts] schema_sources: duplicate shape {shape}")
        source = _pick(item.get("source"), SCHEMA_LANGUAGES, f"{where}: source must be one of {', '.join(SCHEMA_LANGUAGES)}")  # fmt: skip
        hand_kept = _strs(item, "hand_kept", where, ())
        others = tuple(language for language in SCHEMA_LANGUAGES if language != source)
        for language in hand_kept:
            _pick(language, others, f"{where}: hand_kept must name languages other than the source, from {', '.join(others)}")  # fmt: skip
        sources[shape] = SchemaSource(
            shape, source, _strs(item, "generated", where, ()), hand_kept
        )
    return tuple(sources.values())


def _adr_trace(raw: object) -> AdrTrace:
    where = "[adr_trace]"
    table = _table(raw, where)
    _check_keys(table, ADR_TRACE_KEYS, where)
    since = table.get("since")
    if since is not None and (not isinstance(since, datetime.date) or isinstance(since, datetime.datetime)):  # fmt: skip
        raise ConfigError(f"{where}: since must be a date, such as 2026-12-18")
    return AdrTrace(since, _strs(table, "rule_dirs", where, DEFAULT_RULE_DIRS))


def _opt_limit(table: Table, key: str, where: str) -> int | None:
    if key not in table:
        return None
    value = _int(table, key, where, 0)
    if value < 0:
        raise ConfigError(f"{where}: {key} must not be negative")
    return value


def _bool(table: Table, key: str, where: str) -> bool:
    value = table.get(key, False)
    if not isinstance(value, bool):
        raise ConfigError(f"{where}: {key} must be true or false")
    return value


def _share(table: Table, key: str, where: str, default: float) -> float:
    value = table.get(key, default)
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not 0 <= value <= 1
    ):
        raise ConfigError(f"{where}: {key} must be a number from 0 to 1")
    return float(value)


def _modshape(raw: object) -> Modshape:
    where, d = "[modshape]", Modshape()
    table = _table(raw, where)
    _check_keys(table, MODSHAPE_KEYS, where)
    ints = {key: _opt_limit(table, key, where) for key in ("max_fan_in", "max_fan_out", "min_depth", "min_lines")}  # fmt: skip
    return Modshape(
        max_fan_in=d.max_fan_in if ints["max_fan_in"] is None else ints["max_fan_in"],
        max_fan_out=d.max_fan_out
        if ints["max_fan_out"] is None
        else ints["max_fan_out"],
        min_depth=d.min_depth if ints["min_depth"] is None else ints["min_depth"],
        max_forwarding=_share(table, "max_forwarding", where, d.max_forwarding),
        min_lines=d.min_lines if ints["min_lines"] is None else ints["min_lines"],
        min_cohesion=_share(table, "min_cohesion", where, d.min_cohesion),
    )


def _modules(raw: object, layers: Sequence[str]) -> tuple[Module, ...]:
    modules = [_module(name, item, layers) for name, item in _named(raw, "module")]
    _unique_claims(modules)
    names = {module.name for module in modules}
    for module in modules:
        for consumer in module.consumers or ():
            if consumer not in names | {APP_CONSUMER}:
                raise ConfigError(f"[[module]] {module.name}: consumer {consumer!r} names no configured module (or {APP_CONSUMER})")  # fmt: skip
        for allowance in module.cycles_allowed:
            if allowance.module not in names or allowance.module == module.name:
                raise ConfigError(f"[[module]] {module.name}: cycles_allowed module {allowance.module!r} names no other configured module")  # fmt: skip
        for target in module.may_import or ():
            if target not in names:
                raise ConfigError(f"[[module]] {module.name}: may_import {target!r} names no configured module")  # fmt: skip
    return tuple(modules)


def _rejected(raw: object) -> tuple[Rejected, ...]:
    return tuple(
        Rejected(name, _strs(item, "paths", f"[[rejected]] {name}", None), _str(item, "decision", f"[[rejected]] {name}"))
        for name, item in _named(raw, "rejected")
    )  # fmt: skip


def _boundaries(raw: object) -> tuple[Boundary, ...]:
    result: list[Boundary] = []
    for name, item in _named(raw, "boundary"):
        where = f"[[boundary]] {name}"
        command = _strs(item, "command", where, None)
        if not command:
            raise ConfigError(f"{where}: command must not be empty")
        result.append(Boundary(name, command))
    return tuple(result)


def _hygiene(raw: object) -> Hygiene:
    table = _table(raw, "[hygiene]")
    timeout = table.get("pytest_timeout", False)
    if not isinstance(timeout, bool):
        raise ConfigError("[hygiene]: pytest_timeout must be a boolean")
    unpushed = _int(table, "max_unpushed_commits", "[hygiene]", 0) if "max_unpushed_commits" in table else None  # fmt: skip
    root_src = _int(table, "max_root_source_files", "[hygiene]", 0) if "max_root_source_files" in table else None  # fmt: skip
    max_files = _int(table, "max_files_per_dir", "[hygiene]", DEFAULT_MAX_FILES_PER_DIR)
    if max_files < 0:
        raise ConfigError("[hygiene]: max_files_per_dir must be >= 0")
    return Hygiene(
        _strs(table, "require_files", "[hygiene]", ()), timeout, unpushed,
        root_src, _strs(table, "root_source_allow", "[hygiene]", ()),
        max_files, _strs(table, "allowed_top_dirs", "[hygiene]", ()),
    )  # fmt: skip


def _sections(raw: object) -> dict[str, Severity]:
    result: dict[str, Severity] = {}
    for name, value in _table(raw, "[sections]").items():
        where = f"[sections.{name}]"
        if name == "hard-limit":
            raise ConfigError(f"{where}: hard-limit cannot be overridden")
        if name.startswith(SMELL_SECTION_PREFIX) and name.endswith(FULL_SECTION_SUFFIX):
            base = name.removesuffix(FULL_SECTION_SUFFIX)
            raise ConfigError(
                f"{where}: a -full smell section takes its severity from [sections.{base}] or [smells.<id>]"
            )
        result[name] = _pick(_table(value, where).get("severity"), SEVERITIES, f"{where}: severity must be fail or warn")  # fmt: skip
    return result


def _smells(raw: object) -> dict[str, SmellOverride]:
    result: dict[str, SmellOverride] = {}
    for name, value in _table(raw, "[smells]").items():
        where = f"[smells.{name}]"
        table = _table(value, where)
        _check_keys(table, {"severity", "threshold"}, where)
        severity: SmellSeverity | None = (
            _pick(table["severity"], SMELL_SEVERITIES, f"{where}: severity must be fail, warn or off")
            if "severity" in table
            else None
        )  # fmt: skip
        threshold = _int(table, "threshold", where, 0) if "threshold" in table else None
        if threshold is not None and threshold < 0:
            raise ConfigError(f"{where}: threshold must not be negative")
        result[name] = SmellOverride(severity=severity, threshold=threshold)
    return result


def _check_keys(table: Table, allowed: set[str] | frozenset[str], where: str) -> None:
    if unknown := sorted(set(table) - allowed):
        raise ConfigError(f"{where}: unknown key {', '.join(unknown)}")


def _graph(raw: object) -> tuple[Table, int | None]:
    table = _table(raw, "[graph]")
    _check_keys(table, GRAPH_KEYS, "[graph]")
    if "timeout_seconds" not in table:
        return table, None
    timeout = _bound_int(table, "timeout_seconds", "[graph]", 0, low=1)
    limit = MAX_GRAPH_TIMEOUT_SECONDS
    if timeout > limit:
        raise ConfigError(f"[graph]: timeout_seconds must be at most {limit}")
    return table, timeout


def _cpp_compile_commands(table: Table) -> str | None:
    value = table.get("cpp_compile_commands")
    if value is None:
        return None
    return _str(table, "cpp_compile_commands", "[graph]")


def _privacy(raw: object) -> Privacy:
    table = _table(raw, "[privacy]")
    _check_keys(table, PRIVACY_KEYS, "[privacy]")
    return Privacy(
        private_prefixes=_strs(
            table, "private_prefixes", "[privacy]", DEFAULT_PRIVATE_PREFIXES
        ),
        private_namespaces=_strs(
            table, "private_namespaces", "[privacy]", DEFAULT_PRIVATE_NAMESPACES
        ),
    )


def _plans(raw: object) -> tuple[tuple[str, ...], int, float]:
    """The ``[plans]`` globs, new-modules limit and reconcile tolerance."""
    table = _table(raw, "[plans]")
    _check_keys(table, PLANS_KEYS, "[plans]")
    limit = _bound_int(table, "new_modules", "[plans]", DEFAULT_PLAN_NEW_MODULES)
    tolerance = _share(table, "reconcile_tolerance", "[plans]", DEFAULT_RECONCILE_TOLERANCE)  # fmt: skip
    return _strs(table, "globs", "[plans]", DEFAULT_PLAN_GLOBS), limit, tolerance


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
        ("max_exceptions", d.max_exceptions, 0), ("max_accepted", d.max_accepted, 0),
        ("max_batch_accept", d.max_batch_accept, 1),
        ("default_expiry_days", d.default_expiry_days, 1), ("max_expiry_days", d.max_expiry_days, 1),
    )  # fmt: skip
    _check_keys(t, {k for k, _, _ in spec} | {"expiring_within_days"}, where)
    vals = [_bound_int(t, k, where, dv, low) for k, dv, low in spec]
    days = _bound_int(t, "expiring_within_days", where, 0) if "expiring_within_days" in t else None  # fmt: skip
    g = Guardrails(*vals, expiring_within_days=days)
    if g.default_expiry_days > g.max_expiry_days:
        raise ConfigError(f"{where}: default_expiry_days ({g.default_expiry_days}) must not exceed max_expiry_days ({g.max_expiry_days})")  # fmt: skip
    return g


def _hard_limits(raw: object) -> HardLimits:
    where, d = "[hard_limits]", HardLimits()
    t = _table(raw, where)
    lang_keys = ("hard_max_cyclomatic", "hard_max_function_lines", "hard_max_module_lines")  # fmt: skip
    _check_keys(t, {*lang_keys, "hard_max_exceptions", "languages"}, where)
    langs: dict[str, LanguageHardLimits] = {}
    for raw_lang, raw_ov in _table(t.get("languages", {}), f"{where}.languages").items():  # fmt: skip
        lang = LANGUAGE_ALIASES.get(raw_lang.strip().lower(), raw_lang.strip().lower())
        if not lang or lang in langs:
            msg = "language name must not be empty" if not lang else f"duplicate language {lang!r}"  # fmt: skip
            raise ConfigError(f"{where}.languages: {msg}")
        sub = f"{where}.languages.{raw_lang}"
        ov = _table(raw_ov, sub)
        _check_keys(ov, set(lang_keys), sub)
        langs[lang] = LanguageHardLimits(*(_bound_int(ov, k, sub, 1, 1) if k in ov else None for k in lang_keys))  # fmt: skip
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
    _check_keys(item, EXCEPTION_KEYS, where)
    edge, reason = _str(item, "edge", where), _str(item, "reason", where)
    since = item.get("since")
    if not isinstance(since, datetime.date) or isinstance(since, datetime.datetime):
        raise ConfigError(f"{where} {edge}: since must be a date, such as 2026-11-24")
    if len(reason.split()) < MIN_REASON_WORDS:
        raise ConfigError(f"{where} {edge}: reason needs at least {MIN_REASON_WORDS} words")  # fmt: skip
    expires: datetime.date | None = None
    if "expires" in item:
        expires = _expires(item["expires"], f"{where} {edge}")
        if expires < since:
            raise ConfigError(f"{where} {edge}: expires ({expires.isoformat()}) must be on or after since ({since.isoformat()})")  # fmt: skip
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
            raise ConfigError(f"[graph]: python_roots entry {value!r} must be a folder inside the repo, relative to its root")  # fmt: skip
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
                f"and {state} to {STATE}, as docs/cut-over.md describes. Do not run init: it would replace the configured limits"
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
        raise ConfigError(f"agent-practice-sprawl.toml is not valid TOML: {error}") from error  # fmt: skip
    from agent_practice_sprawl.perf_config import parse_perf

    if unknown := sorted(set(data) - TOP_LEVEL_TABLES - REUSE_TABLES):
        raise ConfigError(f"agent-practice-sprawl.toml: unknown table {', '.join(unknown)}")  # fmt: skip
    growth = _table(data.get("growth", {}), "[growth]")
    graph, graph_timeout = _graph(data.get("graph", {}))
    layers = _layers(data.get("layers", {}))
    plan_globs, plan_new_modules, reconcile_tolerance = _plans(data.get("plans", {}))
    folder_warn = _opt_limit(growth, "folder_warn_files", "[growth]")
    test_folder_warn = _opt_limit(growth, "test_folder_warn_files", "[growth]")
    return Config(
        mode=_mode(growth), source=_strs(growth, "source", "[growth]", ("**",)),
        tests=_strs(growth, "tests", "[growth]", ()), modules=_modules(data.get("module", []), layers),
        cyclomatic_limit=_int(growth, "cyclomatic_limit", "[growth]", DEFAULT_CYCLOMATIC_LIMIT),
        warn_lines=_int(growth, "warn_lines", "[growth]", DEFAULT_WARN_LINES),
        dup_min_lines=_int(growth, "dup_min_lines", "[growth]", DEFAULT_DUP_MIN_LINES),
        rejected=_rejected(data.get("rejected", [])), boundaries=_boundaries(data.get("boundary", [])),
        hygiene=_hygiene(data.get("hygiene", {})), section_severity=_sections(data.get("sections", {})),
        generated=_strs(growth, "generated", "[growth]", ()), vendor=_strs(growth, "vendor", "[growth]", ()),
        test_warn_lines=_int(growth, "test_warn_lines", "[growth]", DEFAULT_TEST_WARN_LINES),
        module_warn_lines=_int(growth, "module_warn_lines", "[growth]", DEFAULT_MODULE_WARN_LINES),
        module_decision_limit=_opt_limit(growth, "module_decision_limit", "[growth]"),
        folder_warn_files=DEFAULT_FOLDER_WARN_FILES if folder_warn is None else folder_warn,
        test_folder_warn_files=DEFAULT_TEST_FOLDER_WARN_FILES if test_folder_warn is None else test_folder_warn,
        untested=_strs(growth, "untested", "[growth]", ()),
        base=_base(growth), smells=_smells(data.get("smells", {})),
        python_roots=_python_roots(graph), loose_python=_strs(graph, "loose", "[graph]", ()),
        plan_globs=plan_globs, plan_new_modules=plan_new_modules, reconcile_tolerance=reconcile_tolerance,
        architecture=_architecture(data.get("architecture", {})),
        reuse=parse_settings(data, ConfigError), perf=parse_perf(data.get("perf", [])),
        exceptions=_exceptions(data.get("exception", [])), layers=layers,
        guardrails=_guardrails(data.get("guardrails", {})), hard_limits=_hard_limits(data.get("hard_limits", {})),
        graph_timeout_seconds=graph_timeout, cpp_include_dirs=_strs(graph, "cpp_include_dirs", "[graph]", ()),
        cpp_compile_commands=_cpp_compile_commands(graph), privacy=_privacy(data.get("privacy", {})),
        writes=_writes(data.get("writes", {})), contracts=_contracts(data.get("contracts", {})),
        adr_trace=_adr_trace(data.get("adr_trace", {})), modshape=_modshape(data.get("modshape", {})),
    )  # fmt: skip
