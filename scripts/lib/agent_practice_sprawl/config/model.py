"""The record types a loaded ``agent-practice-sprawl.toml`` is made of, and their defaults."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.reuse_config import ReuseSettings

if TYPE_CHECKING:
    import datetime

    from agent_practice_sprawl.perf_config import PerfBudget

Mode = Literal["observe", "enforce"]
Severity = Literal["fail", "warn"]
SmellSeverity = Literal["fail", "warn", "off"]
Risk = Literal["normal", "security"]
LANGUAGE_ALIASES: Final = {
    "py": "python", "rs": "rust", "ts": "typescript", "tsx": "typescript",
    "js": "javascript", "jsx": "javascript", "sh": "bash", "shell": "bash", "c++": "cpp",
}  # fmt: skip
DEFAULT_PLAN_GLOBS: Final[tuple[str, ...]] = ("docs/**/plans/*.md",)
DEFAULT_PLAN_NEW_MODULES: Final = 6
DEFAULT_RECONCILE_TOLERANCE: Final = 0.25
DEFAULT_PRIVATE_PREFIXES: Final[tuple[str, ...]] = ("_",)
DEFAULT_PRIVATE_NAMESPACES: Final[tuple[str, ...]] = ("detail", "internal")
# The categories rules/capabilities.toml maps imports onto.
CAPABILITIES: Final[tuple[str, ...]] = (
    "subprocess", "network", "database", "ui", "llm", "crypto", "system-bus", "browser",
)  # fmt: skip
BOUNDARY_EDGE_SECTIONS: Final = frozenset({"boundary-edges", "boundary-edges-full"})
DEFAULT_GENERATED_TIMEOUT: Final = 120
DEFAULT_RULE_DIRS: Final[tuple[str, ...]] = ("rules",)
DEFAULT_SQL_CALLS: Final[tuple[str, ...]] = ("execute", "executemany", "executescript", "exec", "query", "run")  # fmt: skip
# Modules that hold no single job: a charter on them is a config error.
CHARTERLESS_MODULES: Final[frozenset[str]] = frozenset({"unassigned", "tests"})
# Consumers may also name the application entry point.
APP_CONSUMER: Final = "app"
DEFAULT_CYCLOMATIC_LIMIT: Final = 15
MIN_REASON_WORDS: Final = 5
DEFAULT_WARN_LINES: Final = 800
DEFAULT_TEST_WARN_LINES: Final = 2000
DEFAULT_MODULE_WARN_LINES: Final = 2000
DEFAULT_FOLDER_WARN_FILES: Final = 20
DEFAULT_TEST_FOLDER_WARN_FILES: Final = 40
DEFAULT_DUP_MIN_LINES: Final = 12
DEFAULT_MAX_EXPIRY_DAYS: Final = 90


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
    """``kind:target`` claims or bare kinds; see ``parse_write_claim``."""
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
