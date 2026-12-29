"""Read the ``[contracts]`` table."""

from __future__ import annotations

from typing import Final

from agent_practice_sprawl.config.model import (
    DEFAULT_GENERATED_TIMEOUT,
    Contracts,
    CppLibrary,
    Generator,
    SchemaSource,
)
from agent_practice_sprawl.config.values import (
    check_keys,
    read_choice,
    read_int,
    read_nonempty_strs,
    read_str,
    read_strs,
    read_table,
    read_tables,
)
from agent_practice_sprawl.sidecar import ConfigError

CONTRACTS_KEYS: Final = frozenset({"ts_packages", "cpp_libraries", "rust_required", "generated", "generated_timeout", "schema_sources"})  # fmt: skip
CPP_LIBRARY_KEYS: Final = frozenset({"name", "lib", "headers"})
GENERATOR_KEYS: Final = frozenset({"name", "command", "outputs", "inputs", "tier"})
SCHEMA_SOURCE_KEYS: Final = frozenset({"shape", "source", "generated", "hand_kept"})
GENERATOR_TIERS: Final = ("fast", "full")
SCHEMA_LANGUAGES: Final = ("rust", "python", "ts")


def parse_contracts(raw: object) -> Contracts:
    where = "[contracts]"
    table = read_table(raw, where)
    check_keys(table, CONTRACTS_KEYS, where)
    libraries: list[CppLibrary] = []
    for item in read_tables(table.get("cpp_libraries", []), "contracts.cpp_libraries"):
        sub = f"{where} cpp_libraries"
        check_keys(item, CPP_LIBRARY_KEYS, sub)
        name = read_str(item, "name", sub)
        libraries.append(CppLibrary(name, read_str(item, "lib", f"{sub} {name}"), read_strs(item, "headers", f"{sub} {name}", None)))  # fmt: skip
    timeout = read_int(table, "generated_timeout", where, DEFAULT_GENERATED_TIMEOUT)
    if timeout <= 0:
        raise ConfigError(f"{where}: generated_timeout must be a positive integer")
    return Contracts(
        read_strs(table, "ts_packages", where, ()), tuple(libraries), read_strs(table, "rust_required", where, ()),
        _generators(table.get("generated", [])), timeout, _schema_sources(table.get("schema_sources", [])),
    )  # fmt: skip


def _generators(raw: object) -> tuple[Generator, ...]:
    generators: dict[str, Generator] = {}
    for item in read_tables(raw, "contracts.generated"):
        check_keys(item, GENERATOR_KEYS, "[contracts] generated")
        name = read_str(item, "name", "[contracts] generated")
        where = f"[contracts] generated {name}"
        if name in generators:
            raise ConfigError(f"[contracts] generated: duplicate generator {name}")
        tier = read_choice(item.get("tier", "fast"), GENERATOR_TIERS, f"{where}: tier must be one of {', '.join(GENERATOR_TIERS)}")  # fmt: skip
        generators[name] = Generator(name, read_nonempty_strs(item, "command", where), read_nonempty_strs(item, "outputs", where), read_strs(item, "inputs", where, ()), tier)  # fmt: skip
    return tuple(generators.values())


def _schema_sources(raw: object) -> tuple[SchemaSource, ...]:
    sources: dict[str, SchemaSource] = {}
    for item in read_tables(raw, "contracts.schema_sources"):
        check_keys(item, SCHEMA_SOURCE_KEYS, "[contracts] schema_sources")
        shape = read_str(item, "shape", "[contracts] schema_sources")
        where = f"[contracts] schema_sources {shape}"
        if shape in sources:
            raise ConfigError(f"[contracts] schema_sources: duplicate shape {shape}")
        source = read_choice(item.get("source"), SCHEMA_LANGUAGES, f"{where}: source must be one of {', '.join(SCHEMA_LANGUAGES)}")  # fmt: skip
        hand_kept = read_strs(item, "hand_kept", where, ())
        others = tuple(language for language in SCHEMA_LANGUAGES if language != source)
        for language in hand_kept:
            read_choice(language, others, f"{where}: hand_kept must name languages other than the source, from {', '.join(others)}")  # fmt: skip
        sources[shape] = SchemaSource(
            shape, source, read_strs(item, "generated", where, ()), hand_kept
        )
    return tuple(sources.values())
