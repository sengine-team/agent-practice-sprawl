"""Load and validate a repo's ``agent-practice-sprawl.toml``."""

from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config.charters import parse_modules
from agent_practice_sprawl.config.contracts import parse_contracts
from agent_practice_sprawl.config.limits import (
    parse_exceptions,
    parse_guardrails,
    parse_hard_limits,
    parse_hygiene,
    parse_sections,
    parse_smells,
)
from agent_practice_sprawl.config.model import (
    DEFAULT_CYCLOMATIC_LIMIT,
    DEFAULT_DUP_MIN_LINES,
    DEFAULT_FOLDER_WARN_FILES,
    DEFAULT_MODULE_WARN_LINES,
    DEFAULT_TEST_FOLDER_WARN_FILES,
    DEFAULT_TEST_WARN_LINES,
    DEFAULT_WARN_LINES,
    Config,
)
from agent_practice_sprawl.config.tables import (
    parse_adr_trace,
    parse_architecture,
    parse_base,
    parse_boundaries,
    parse_cpp_compile_commands,
    parse_graph,
    parse_layers,
    parse_mode,
    parse_modshape,
    parse_plans,
    parse_privacy,
    parse_python_roots,
    parse_rejected,
    parse_writes,
)
from agent_practice_sprawl.config.values import (
    Table,
    read_int,
    read_opt_limit,
    read_strs,
    read_table,
)
from agent_practice_sprawl.names import CONFIG, PREVIOUS_RELEASES, STATE
from agent_practice_sprawl.reuse_config import REUSE_TABLES, parse_settings
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from pathlib import Path
TOP_LEVEL_TABLES: Final[frozenset[str]] = frozenset(
    {
        "growth", "module", "rejected", "boundary", "hygiene", "sections", "smells",
        "graph", "plans", "architecture", "perf", "exception", "layers",
        "guardrails", "hard_limits", "privacy", "writes", "contracts", "adr_trace", "modshape",
    }
)  # fmt: skip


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
    from agent_practice_sprawl.config.perf import parse_perf

    if unknown := sorted(set(data) - TOP_LEVEL_TABLES - REUSE_TABLES):
        raise ConfigError(f"agent-practice-sprawl.toml: unknown table {', '.join(unknown)}")  # fmt: skip
    growth = read_table(data.get("growth", {}), "[growth]")
    graph, graph_timeout = parse_graph(data.get("graph", {}))
    layers = parse_layers(data.get("layers", {}))
    plan_globs, plan_new_modules, reconcile_tolerance = parse_plans(
        data.get("plans", {})
    )
    folder_warn = read_opt_limit(growth, "folder_warn_files", "[growth]")
    test_folder_warn = read_opt_limit(growth, "test_folder_warn_files", "[growth]")
    return Config(
        mode=parse_mode(growth), source=read_strs(growth, "source", "[growth]", ("**",)),
        tests=read_strs(growth, "tests", "[growth]", ()), modules=parse_modules(data.get("module", []), layers),
        cyclomatic_limit=read_int(growth, "cyclomatic_limit", "[growth]", DEFAULT_CYCLOMATIC_LIMIT),
        warn_lines=read_int(growth, "warn_lines", "[growth]", DEFAULT_WARN_LINES),
        dup_min_lines=read_int(growth, "dup_min_lines", "[growth]", DEFAULT_DUP_MIN_LINES),
        rejected=parse_rejected(data.get("rejected", [])), boundaries=parse_boundaries(data.get("boundary", [])),
        hygiene=parse_hygiene(data.get("hygiene", {})), section_severity=parse_sections(data.get("sections", {})),
        generated=read_strs(growth, "generated", "[growth]", ()), vendor=read_strs(growth, "vendor", "[growth]", ()),
        test_warn_lines=read_int(growth, "test_warn_lines", "[growth]", DEFAULT_TEST_WARN_LINES),
        module_warn_lines=read_int(growth, "module_warn_lines", "[growth]", DEFAULT_MODULE_WARN_LINES),
        module_decision_limit=read_opt_limit(growth, "module_decision_limit", "[growth]"),
        folder_warn_files=DEFAULT_FOLDER_WARN_FILES if folder_warn is None else folder_warn,
        test_folder_warn_files=DEFAULT_TEST_FOLDER_WARN_FILES if test_folder_warn is None else test_folder_warn,
        untested=read_strs(growth, "untested", "[growth]", ()),
        base=parse_base(growth), smells=parse_smells(data.get("smells", {})),
        python_roots=parse_python_roots(graph), loose_python=read_strs(graph, "loose", "[graph]", ()),
        plan_globs=plan_globs, plan_new_modules=plan_new_modules, reconcile_tolerance=reconcile_tolerance,
        architecture=parse_architecture(data.get("architecture", {})),
        reuse=parse_settings(data, ConfigError), perf=parse_perf(data.get("perf", [])),
        exceptions=parse_exceptions(data.get("exception", [])), layers=layers,
        guardrails=parse_guardrails(data.get("guardrails", {})), hard_limits=parse_hard_limits(data.get("hard_limits", {})),
        graph_timeout_seconds=graph_timeout, cpp_include_dirs=read_strs(graph, "cpp_include_dirs", "[graph]", ()),
        cpp_compile_commands=parse_cpp_compile_commands(graph), privacy=parse_privacy(data.get("privacy", {})),
        writes=parse_writes(data.get("writes", {})), contracts=parse_contracts(data.get("contracts", {})),
        adr_trace=parse_adr_trace(data.get("adr_trace", {})), modshape=parse_modshape(data.get("modshape", {})),
    )  # fmt: skip
