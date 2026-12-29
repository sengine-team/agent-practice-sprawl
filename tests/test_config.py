from __future__ import annotations

import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from agent_practice_sprawl.config import load_config
from agent_practice_sprawl.config.model import (
    AdrTrace,
    Contracts,
    CppLibrary,
    CycleAllowance,
    Generator,
    Privacy,
    SchemaSource,
)
from agent_practice_sprawl.files import TEST_GLOBS
from agent_practice_sprawl.init.path_scope import PathScope
from agent_practice_sprawl.init.proposal import propose
from agent_practice_sprawl.init.scaffold import agent_practice_sprawl_toml
from agent_practice_sprawl.sidecar import ConfigError

CYCLE_REASON = "the two parsers share one token table today"
CYCLE_MODULES = '[[module]]\nname = "a"\npaths = ["a/**"]\nbudget_lines = 10\nreason = "r"\n{extra}\n[[module]]\nname = "b"\npaths = ["b/**"]\nbudget_lines = 10\nreason = "r"\n'


def write(root: Path, text: str) -> None:
    (root / "agent-practice-sprawl.toml").write_text(text)


def test_defaults_when_only_growth_table(tmp_path: Path) -> None:
    write(tmp_path, "[growth]\n")
    cfg = load_config(tmp_path)
    assert cfg.mode == "observe"
    assert cfg.cyclomatic_limit == 15
    assert cfg.warn_lines == 800
    assert cfg.dup_min_lines == 12
    assert cfg.modules == ()
    assert cfg.source == ("**",)
    assert cfg.tests == ()
    assert cfg.section_severity == {}
    assert cfg.hygiene.require_files == ()
    assert cfg.hygiene.pytest_timeout is False
    assert cfg.hygiene.max_unpushed_commits is None


def test_module_needs_budget_and_reason(tmp_path: Path) -> None:
    write(tmp_path, '[growth]\n[[module]]\nname="a"\npaths=["a/**"]\n')
    with pytest.raises(ConfigError, match="budget_lines"):
        load_config(tmp_path)


def test_module_needs_reason(tmp_path: Path) -> None:
    write(tmp_path, '[[module]]\nname="a"\npaths=["a/**"]\nbudget_lines=10\n')
    with pytest.raises(ConfigError, match="reason"):
        load_config(tmp_path)


def test_unknown_mode_rejected(tmp_path: Path) -> None:
    write(tmp_path, '[growth]\nmode="loud"\n')
    with pytest.raises(ConfigError, match="mode"):
        load_config(tmp_path)


def test_empty_base_rejected(tmp_path: Path) -> None:
    write(tmp_path, '[growth]\nbase=""\n')
    with pytest.raises(ConfigError, match="base"):
        load_config(tmp_path)


def test_duplicate_module_names_rejected(tmp_path: Path) -> None:
    module = '[[module]]\nname="a"\npaths=["a/**"]\nbudget_lines=10\nreason="why"\n'
    write(tmp_path, "[growth]\n" + module + module)
    with pytest.raises(ConfigError, match="duplicate module"):
        load_config(tmp_path)


def test_duplicate_rejected_names_rejected(tmp_path: Path) -> None:
    entry = '[[rejected]]\nname="old"\npaths=["old/**"]\ndecision="no"\n'
    write(tmp_path, entry + entry)
    with pytest.raises(ConfigError, match="duplicate rejected name: old"):
        load_config(tmp_path)


def test_duplicate_boundary_names_rejected(tmp_path: Path) -> None:
    entry = '[[boundary]]\nname="layers"\ncommand=["true"]\n'
    write(tmp_path, entry + entry)
    with pytest.raises(ConfigError, match="duplicate boundary name: layers"):
        load_config(tmp_path)


def test_missing_file_is_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"agent-practice-sprawl\.toml"):
        load_config(tmp_path)


def test_invalid_toml_is_config_error(tmp_path: Path) -> None:
    write(tmp_path, "[growth\n")
    with pytest.raises(ConfigError, match=r"agent-practice-sprawl\.toml"):
        load_config(tmp_path)


def test_unknown_top_level_table_named(tmp_path: Path) -> None:
    write(tmp_path, "[growth]\n[surprise]\nx = 1\n")
    with pytest.raises(ConfigError, match="surprise"):
        load_config(tmp_path)


def test_full_config_round_trip(tmp_path: Path) -> None:
    write(
        tmp_path,
        """
[growth]
mode = "enforce"
source = ["src/**"]
tests = ["tests/**"]
cyclomatic_limit = 10
warn_lines = 500
dup_min_lines = 8

[[module]]
name = "core"
paths = ["src/core/**"]
budget_lines = 1200
reason = "central logic"

[[rejected]]
name = "legacy"
paths = ["old/**"]
decision = "do not extend"

[[boundary]]
name = "layers"
command = ["lint-imports", "--config", "x.ini"]

[hygiene]
require_files = ["README.md"]
pytest_timeout = true
max_unpushed_commits = 3
max_root_source_files = 1
root_source_allow = ["install.sh"]

[sections.functions]
severity = "fail"

[sections.clones]
severity = "warn"
""",
    )
    cfg = load_config(tmp_path)
    assert cfg.mode == "enforce"
    assert cfg.source == ("src/**",)
    assert cfg.tests == ("tests/**",)
    assert (cfg.cyclomatic_limit, cfg.warn_lines, cfg.dup_min_lines) == (10, 500, 8)
    assert cfg.modules[0].name == "core"
    assert cfg.modules[0].paths == ("src/core/**",)
    assert cfg.modules[0].budget_lines == 1200
    assert cfg.rejected[0].decision == "do not extend"
    assert cfg.boundaries[0].command == ("lint-imports", "--config", "x.ini")
    assert cfg.hygiene.require_files == ("README.md",)
    assert cfg.hygiene.pytest_timeout is True
    assert cfg.hygiene.max_unpushed_commits == 3
    assert cfg.hygiene.max_root_source_files == 1
    assert cfg.hygiene.root_source_allow == ("install.sh",)
    assert cfg.section_severity == {"functions": "fail", "clones": "warn"}


def test_bad_section_severity_named(tmp_path: Path) -> None:
    write(tmp_path, '[sections.functions]\nseverity = "loud"\n')
    with pytest.raises(ConfigError, match=r"sections\.functions"):
        load_config(tmp_path)


def test_wrong_type_names_key(tmp_path: Path) -> None:
    write(tmp_path, '[growth]\ncyclomatic_limit = "ten"\n')
    with pytest.raises(ConfigError, match="cyclomatic_limit"):
        load_config(tmp_path)


def test_bool_is_not_an_int(tmp_path: Path) -> None:
    write(tmp_path, "[growth]\nwarn_lines = true\n")
    with pytest.raises(ConfigError, match="warn_lines"):
        load_config(tmp_path)


CHARTER_MODULE = (
    '[[module]]\nname="{name}"\npaths=["{name}/**"]\nbudget_lines=10\nreason="why"\n'
)


def test_charter_fields_parsed(tmp_path: Path) -> None:
    write(
        tmp_path,
        '[growth]\ngenerated = ["**/gen/**"]\nvendor = ["vendor/**"]\n'
        + CHARTER_MODULE.format(name="core")
        + CHARTER_MODULE.format(name="proofs")
        + 'owns = "proof checking"\ncapabilities = ["network", "llm"]\n'
        + 'consumers = ["core", "app"]\nrisk = "security"\n',
    )
    cfg = load_config(tmp_path)
    proofs = cfg.modules[1]
    assert proofs.owns == "proof checking"
    assert proofs.capabilities == ("network", "llm")
    assert proofs.consumers == ("core", "app")
    assert proofs.risk == "security"
    assert cfg.generated == ("**/gen/**",)
    assert cfg.vendor == ("vendor/**",)


def test_charter_optional(tmp_path: Path) -> None:
    write(tmp_path, "[growth]\n" + CHARTER_MODULE.format(name="core"))
    cfg = load_config(tmp_path)
    module = cfg.modules[0]
    assert module.owns is None
    assert module.capabilities is None
    assert module.consumers is None
    assert module.risk == "normal"
    assert cfg.generated == ()
    assert cfg.vendor == ()


def test_unknown_capability_rejected(tmp_path: Path) -> None:
    write(
        tmp_path,
        CHARTER_MODULE.format(name="core") + 'capabilities = ["telepathy"]\n',
    )
    with pytest.raises(ConfigError, match="telepathy") as info:
        load_config(tmp_path)
    assert "system-bus" in str(info.value)


def test_consumer_must_name_module(tmp_path: Path) -> None:
    write(
        tmp_path,
        CHARTER_MODULE.format(name="core") + 'consumers = ["ghost"]\n',
    )
    with pytest.raises(ConfigError, match="ghost"):
        load_config(tmp_path)


def test_consumer_may_be_declared_later(tmp_path: Path) -> None:
    write(
        tmp_path,
        CHARTER_MODULE.format(name="core")
        + 'consumers = ["later"]\n'
        + CHARTER_MODULE.format(name="later"),
    )
    assert load_config(tmp_path).modules[0].consumers == ("later",)


def test_bad_risk_rejected(tmp_path: Path) -> None:
    write(tmp_path, CHARTER_MODULE.format(name="core") + 'risk = "scary"\n')
    with pytest.raises(ConfigError, match="risk"):
        load_config(tmp_path)


@pytest.mark.parametrize("key", ["capabilities", "consumers"])
def test_charter_list_wrong_type_names_key(tmp_path: Path, key: str) -> None:
    write(tmp_path, CHARTER_MODULE.format(name="core") + f"{key} = 3\n")
    with pytest.raises(ConfigError, match=key):
        load_config(tmp_path)


def test_owns_wrong_type_names_key(tmp_path: Path) -> None:
    write(tmp_path, CHARTER_MODULE.format(name="core") + "owns = 3\n")
    with pytest.raises(ConfigError, match="owns"):
        load_config(tmp_path)


@pytest.mark.parametrize("name", ["unassigned", "tests"])
def test_charter_rejected_on_charterless_modules(tmp_path: Path, name: str) -> None:
    write(tmp_path, CHARTER_MODULE.format(name=name) + 'owns = "x"\n')
    with pytest.raises(ConfigError, match=name):
        load_config(tmp_path)


def test_module_tests_globs_parsed(tmp_path: Path) -> None:
    write(
        tmp_path,
        CHARTER_MODULE.format(name="core")
        + 'tests = ["tests/test_core*.py", "tests/core/**"]\n'
        + CHARTER_MODULE.format(name="other"),
    )
    cfg = load_config(tmp_path)
    assert cfg.modules[0].tests == ("tests/test_core*.py", "tests/core/**")
    assert cfg.modules[1].tests == ()


@pytest.mark.parametrize("value", ["3", '"tests/**"', "[1]"])
def test_module_tests_globs_wrong_type_rejected(tmp_path: Path, value: str) -> None:
    write(tmp_path, CHARTER_MODULE.format(name="core") + f"tests = {value}\n")
    with pytest.raises(ConfigError, match=r"\[\[module\]\] core: tests must be"):
        load_config(tmp_path)


@pytest.mark.parametrize("key", ["generated", "vendor"])
def test_glob_lists_wrong_type_name_key(tmp_path: Path, key: str) -> None:
    write(tmp_path, f"[growth]\n{key} = 3\n")
    with pytest.raises(ConfigError, match=key):
        load_config(tmp_path)


def test_init_proposes_eight_line_copies(tmp_path: Path) -> None:
    layout = propose(["src/a.py"], PathScope(), {}, TEST_GLOBS)
    text = agent_practice_sprawl_toml(layout, {"src/a.py": 3}, date(2026, 1, 1))
    assert "dup_min_lines = 8\n" in text
    write(tmp_path, text)
    assert load_config(tmp_path).dup_min_lines == 8


def test_graph_python_roots_parsed_and_normalized(tmp_path: Path) -> None:
    write(tmp_path, '[growth]\n[graph]\npython_roots = ["lib/", "./tools", "lib"]\n')
    assert load_config(tmp_path).python_roots == ("lib", "tools")


def test_graph_python_roots_default_empty(tmp_path: Path) -> None:
    write(tmp_path, "[growth]\n")
    assert load_config(tmp_path).python_roots == ()


@pytest.mark.parametrize("value", ["true", "'30'", "1.5", "0", "-1", "2147484"])
def test_graph_timeout_rejects_invalid_seconds(tmp_path: Path, value: str) -> None:
    write(tmp_path, f"[graph]\ntimeout_seconds = {value}\n")
    with pytest.raises(ConfigError, match=r"\[graph\]: timeout_seconds"):
        load_config(tmp_path)


def test_reuse_timeout_parses(tmp_path: Path) -> None:
    write(tmp_path, "[reuse]\ntimeout_seconds = 60\n")
    assert load_config(tmp_path).reuse.timeout_seconds == 60
    write(tmp_path, "[growth]\n")
    assert load_config(tmp_path).reuse.timeout_seconds is None


@pytest.mark.parametrize("value", ["0", "-1", "true", '"60"', "1.5", "2147484"])
def test_reuse_timeout_rejects_invalid_seconds(tmp_path: Path, value: str) -> None:
    write(tmp_path, f"[reuse]\ntimeout_seconds = {value}\n")
    with pytest.raises(ConfigError, match=r"\[reuse\]: timeout_seconds"):
        load_config(tmp_path)


def test_graph_unknown_key_rejected(tmp_path: Path) -> None:
    write(tmp_path, '[growth]\n[graph]\nroots = ["lib"]\n')
    with pytest.raises(ConfigError, match=r"\[graph\]: unknown key roots"):
        load_config(tmp_path)


@pytest.mark.parametrize("value", ['"lib"', '["/abs"]', '["../up"]', '[""]', "[1]"])
def test_graph_bad_python_roots_rejected(tmp_path: Path, value: str) -> None:
    write(tmp_path, f"[growth]\n[graph]\npython_roots = {value}\n")
    with pytest.raises(ConfigError, match="python_roots"):
        load_config(tmp_path)


def test_graph_loose_globs_parsed(tmp_path: Path) -> None:
    write(tmp_path, '[growth]\n[graph]\nloose = ["**/hooks/**"]\n')
    assert load_config(tmp_path).loose_python == ("**/hooks/**",)


def test_graph_loose_wrong_type_rejected(tmp_path: Path) -> None:
    write(tmp_path, "[growth]\n[graph]\nloose = 3\n")
    with pytest.raises(ConfigError, match="loose"):
        load_config(tmp_path)


def test_plans_globs_default_and_override(tmp_path: Path) -> None:
    write(tmp_path, "[growth]\n")
    assert load_config(tmp_path).plan_globs == ("docs/**/plans/*.md",)
    write(tmp_path, '[plans]\nglobs = ["plans/*.md"]\n')
    assert load_config(tmp_path).plan_globs == ("plans/*.md",)
    write(tmp_path, "[plans]\nglob = []\n")
    with pytest.raises(ConfigError, match="unknown key glob"):
        load_config(tmp_path)


def test_plans_new_modules_default_and_override(tmp_path: Path) -> None:
    write(tmp_path, "[growth]\n")
    assert load_config(tmp_path).plan_new_modules == 6
    write(tmp_path, "[plans]\nnew_modules = 10\n")
    assert load_config(tmp_path).plan_new_modules == 10
    write(tmp_path, "[plans]\nnew_modules = 0\n")
    assert load_config(tmp_path).plan_new_modules == 0


@pytest.mark.parametrize("value", ['"6"', "true", "6.5", "-1"])
def test_plans_new_modules_must_be_a_whole_number(tmp_path: Path, value: str) -> None:
    write(tmp_path, f"[plans]\nnew_modules = {value}\n")
    with pytest.raises(ConfigError, match="new_modules must be a whole number"):
        load_config(tmp_path)


def test_cpp_graph_keys_default_empty(tmp_path: Path) -> None:
    write(tmp_path, "[growth]\n")
    cfg = load_config(tmp_path)
    assert cfg.cpp_include_dirs == ()
    assert cfg.cpp_compile_commands is None


def test_cpp_graph_keys_parsed(tmp_path: Path) -> None:
    write(tmp_path, '[graph]\ncpp_include_dirs = ["include", "src"]\ncpp_compile_commands = "build/compile_commands.json"\n')  # fmt: skip
    cfg = load_config(tmp_path)
    assert cfg.cpp_include_dirs == ("include", "src")
    assert cfg.cpp_compile_commands == "build/compile_commands.json"


@pytest.mark.parametrize("text", ["cpp_include_dirs = 3", "cpp_compile_commands = 3"])
def test_cpp_graph_keys_wrong_type_rejected(tmp_path: Path, text: str) -> None:
    write(tmp_path, f"[graph]\n{text}\n")
    with pytest.raises(ConfigError, match="cpp_"):
        load_config(tmp_path)


def test_cycles_allowed_default_empty(tmp_path: Path) -> None:
    write(tmp_path, CYCLE_MODULES.format(extra=""))
    assert all(module.cycles_allowed == () for module in load_config(tmp_path).modules)


def test_cycles_allowed_parsed(tmp_path: Path) -> None:
    write(
        tmp_path,
        CYCLE_MODULES.format(
            extra=f'cycles_allowed = [{{ module = "b", reason = "{CYCLE_REASON}" }}]'
        ),
    )
    module = load_config(tmp_path).modules[0]
    assert module.cycles_allowed == (CycleAllowance("b", CYCLE_REASON),)


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (
            f'{{ module = "zzz", reason = "{CYCLE_REASON}" }}',
            "names no other configured module",
        ),
        (
            f'{{ module = "a", reason = "{CYCLE_REASON}" }}',
            "names no other configured module",
        ),
        ('{ module = "b", reason = "short" }', "needs at least 5 words"),
        ('{ module = "b" }', "missing required key reason"),
        (
            f'{{ module = "b", reason = "{CYCLE_REASON}", until = 1 }}',
            "unknown key until",
        ),
    ],
)
def test_cycles_allowed_bad_entry_rejected(
    tmp_path: Path, entry: str, message: str
) -> None:
    write(tmp_path, CYCLE_MODULES.format(extra=f"cycles_allowed = [{entry}]"))
    with pytest.raises(ConfigError, match=message):
        load_config(tmp_path)


def test_cycles_allowed_not_a_list_rejected(tmp_path: Path) -> None:
    write(tmp_path, CYCLE_MODULES.format(extra='cycles_allowed = "b"'))
    with pytest.raises(ConfigError, match="cycles_allowed must be a list"):
        load_config(tmp_path)


def test_cycles_allowed_on_charterless_module_rejected(tmp_path: Path) -> None:
    write(tmp_path, f'[[module]]\nname = "unassigned"\npaths = []\nbudget_lines = 1\nreason = "r"\ncycles_allowed = [{{ module = "b", reason = "{CYCLE_REASON}" }}]\n')  # fmt: skip
    with pytest.raises(ConfigError, match="takes no charter"):
        load_config(tmp_path)


def test_privacy_defaults(tmp_path: Path) -> None:
    write(tmp_path, "[growth]\n")
    assert load_config(tmp_path).privacy == Privacy(("_",), ("detail", "internal"))


def test_privacy_keys_parsed(tmp_path: Path) -> None:
    write(
        tmp_path,
        '[privacy]\nprivate_prefixes = ["_", "impl_"]\nprivate_namespaces = ["detail"]\n',
    )
    assert load_config(tmp_path).privacy == Privacy(("_", "impl_"), ("detail",))


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("private_prefixes = 1", "private_prefixes"),
        ('private_namespaces = "detail"', "private_namespaces"),
        ('hidden = ["x"]', r"\[privacy\]: unknown key hidden"),
    ],
)
def test_privacy_bad_keys_rejected(tmp_path: Path, text: str, message: str) -> None:
    write(tmp_path, f"[privacy]\n{text}\n")
    with pytest.raises(ConfigError, match=message):
        load_config(tmp_path)


def test_owns_writes_and_writes_defaults(tmp_path: Path) -> None:
    write(
        tmp_path,
        "[growth]\n"
        + CHARTER_MODULE.format(name="core")
        + 'owns_writes = ["fs:.sprawl/baseline.json", "env:SPRAWL_*", "sql:runs", "fs"]\n'
        + CHARTER_MODULE.format(name="other"),
    )
    cfg = load_config(tmp_path)
    core, other = cfg.modules
    assert core.owns_writes == (
        "fs:.sprawl/baseline.json",
        "env:SPRAWL_*",
        "sql:runs",
        "fs",
    )
    assert other.owns_writes == ()
    assert cfg.writes.sql_calls == (
        "execute",
        "executemany",
        "executescript",
        "exec",
        "query",
        "run",
    )
    assert cfg.writes.ignore_targets == ()


def test_writes_table_parsed(tmp_path: Path) -> None:
    write(
        tmp_path,
        '[growth]\n[writes]\nsql_calls = ["run_sql"]\nignore_targets = ["fs:.cache/**"]\n',
    )
    cfg = load_config(tmp_path)
    assert cfg.writes.sql_calls == ("run_sql",)
    assert cfg.writes.ignore_targets == ("fs:.cache/**",)


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ('sql_calls = ["x"]\nbogus = 1\n', "unknown key bogus"),
        ('ignore_targets = ["env:X"]\n', "fs:"),
        ('ignore_targets = ["fs:"]\n', "fs:"),
    ],
)
def test_writes_table_rejects(tmp_path: Path, table: str, message: str) -> None:
    write(tmp_path, f"[growth]\n[writes]\n{table}")
    with pytest.raises(ConfigError, match=message):
        load_config(tmp_path)


@pytest.mark.parametrize(
    "entry",
    [
        "attr",
        "attr:core",
        "net:host",
        "fs:",
        "env:",
        "sql:",
        "sql:a b",
        "env:A*B",
        "fs:/abs",
        "fs:../up",
    ],
)
def test_owns_writes_bad_entry(tmp_path: Path, entry: str) -> None:
    write(
        tmp_path,
        "[growth]\n"
        + CHARTER_MODULE.format(name="core")
        + f'owns_writes = ["{entry}"]\n',
    )
    with pytest.raises(ConfigError, match="owns_writes"):
        load_config(tmp_path)


def test_owns_writes_duplicate_claim_across_modules(tmp_path: Path) -> None:
    claim = 'owns_writes = ["fs:data/**"]\n'
    write(
        tmp_path,
        "[growth]\n"
        + CHARTER_MODULE.format(name="a")
        + claim
        + CHARTER_MODULE.format(name="b")
        + claim,
    )
    with pytest.raises(ConfigError, match=r"fs:data/\*\*.*a.*b"):
        load_config(tmp_path)


def test_bare_kind_may_repeat_across_modules(tmp_path: Path) -> None:
    write(
        tmp_path,
        "[growth]\n"
        + CHARTER_MODULE.format(name="a")
        + 'owns_writes = ["fs"]\n'
        + CHARTER_MODULE.format(name="b")
        + 'owns_writes = ["fs"]\n',
    )
    assert [m.owns_writes for m in load_config(tmp_path).modules] == [("fs",), ("fs",)]


def test_owns_writes_is_a_charter_key(tmp_path: Path) -> None:
    write(
        tmp_path,
        '[growth]\n[[module]]\nname="tests"\npaths=[]\nbudget_lines=1\nreason="r"\nowns_writes=[]\n',
    )
    with pytest.raises(ConfigError, match="no charter"):
        load_config(tmp_path)


def test_contracts_and_adr_trace_defaults(tmp_path: Path) -> None:
    write(tmp_path, "[growth]\n")
    cfg = load_config(tmp_path)
    assert cfg.contracts == Contracts()
    assert cfg.contracts.ts_packages == ()
    assert cfg.contracts.cpp_libraries == ()
    assert cfg.contracts.rust_required == ()
    assert cfg.contracts.generated == ()
    assert cfg.contracts.generated_timeout == 120
    assert cfg.contracts.schema_sources == ()
    assert cfg.adr_trace == AdrTrace(None, ("rules",))


def test_contracts_and_adr_trace_parsed(tmp_path: Path) -> None:
    write(
        tmp_path,
        '[contracts]\nts_packages = ["packages/api"]\nrust_required = ["core"]\n'
        '[[contracts.cpp_libraries]]\nname = "codec"\nlib = "build/libcodec.so"\n'
        'headers = ["include/codec"]\n'
        '[adr_trace]\nsince = 2026-12-18\nrule_dirs = ["rules", "lint"]\n',
    )
    cfg = load_config(tmp_path)
    assert cfg.contracts == Contracts(
        ("packages/api",),
        (CppLibrary("codec", "build/libcodec.so", ("include/codec",)),),
        ("core",),
    )
    assert cfg.adr_trace == AdrTrace(date(2026, 12, 18), ("rules", "lint"))


def test_contracts_generated_and_schema_sources_parsed(tmp_path: Path) -> None:
    write(
        tmp_path,
        "[contracts]\ngenerated_timeout = 30\ngenerated = [\n"
        '  { name = "client", command = ["just", "gen"], outputs = ["web/api/**"] },\n'
        '  { name = "proto", command = ["buf", "generate"], outputs = ["gen/**"],'
        ' inputs = ["proto/**"], tier = "full" },\n]\nschema_sources = [\n'
        '  { shape = "order", source = "rust", generated = ["web/api/**"] },\n'
        '  { shape = "user", source = "python", hand_kept = ["ts"] },\n]\n',
    )
    contracts = load_config(tmp_path).contracts
    assert contracts.generated == (
        Generator("client", ("just", "gen"), ("web/api/**",)),
        Generator("proto", ("buf", "generate"), ("gen/**",), ("proto/**",), "full"),
    )
    assert contracts.generated[0].inputs == ()
    assert contracts.generated[0].tier == "fast"
    assert contracts.generated_timeout == 30
    assert contracts.schema_sources == (
        SchemaSource("order", "rust", ("web/api/**",)),
        SchemaSource("user", "python", (), ("ts",)),
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            '[[contracts.generated]]\nname = "g"\noutputs = ["o"]\n',
            "missing required key command",
        ),
        (
            '[[contracts.generated]]\nname = "g"\ncommand = []\noutputs = ["o"]\n',
            "command must not be empty",
        ),
        (
            '[[contracts.generated]]\nname = "g"\ncommand = ["x"]\n',
            "missing required key outputs",
        ),
        (
            '[[contracts.generated]]\nname = "g"\ncommand = ["x"]\noutputs = []\n',
            "outputs must not be empty",
        ),
        (
            '[[contracts.generated]]\nname = "g"\ncommand = ["x"]\noutputs = ["o"]\n'
            'tier = "slow"\n',
            "tier must be",
        ),
        (
            '[[contracts.generated]]\nname = "g"\ncommand = ["x"]\noutputs = ["o"]\n'
            "bogus = 1\n",
            "unknown key bogus",
        ),
        (
            '[[contracts.generated]]\nname = "g"\ncommand = ["x"]\noutputs = ["o"]\n'
            '[[contracts.generated]]\nname = "g"\ncommand = ["y"]\noutputs = ["p"]\n',
            "duplicate generator g",
        ),
        ("[contracts]\ngenerated_timeout = 0\n", "generated_timeout must be"),
        ('[contracts]\ngenerated_timeout = "9"\n', "generated_timeout must be"),
        (
            '[[contracts.schema_sources]]\nshape = "s"\nsource = "go"\n',
            "source must be",
        ),
        (
            '[[contracts.schema_sources]]\nshape = "s"\nsource = "rust"\n'
            'hand_kept = ["java"]\n',
            "hand_kept",
        ),
        (
            '[[contracts.schema_sources]]\nshape = "s"\nsource = "rust"\n'
            'hand_kept = ["rust"]\n',
            "hand_kept",
        ),
        (
            '[[contracts.schema_sources]]\nsource = "rust"\n',
            "missing required key shape",
        ),
        (
            '[[contracts.schema_sources]]\nshape = "s"\nsource = "rust"\n'
            '[[contracts.schema_sources]]\nshape = "s"\nsource = "ts"\n',
            "duplicate shape s",
        ),
    ],
)
def test_contracts_generated_and_schema_sources_rejects(
    tmp_path: Path, text: str, message: str
) -> None:
    write(tmp_path, text)
    with pytest.raises(ConfigError, match=message):
        load_config(tmp_path)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            '[[contracts.cpp_libraries]]\nname = "c"\nlib = "l.so"\n',
            "missing required key headers",
        ),
        (
            '[[contracts.cpp_libraries]]\nname = "c"\nheaders = []\n',
            "missing required key lib",
        ),
        (
            '[[contracts.cpp_libraries]]\nlib = "l.so"\nheaders = []\n',
            "missing required key name",
        ),
        ('[contracts]\nts_packages = "x"\n', "ts_packages must be a list"),
        ("[contracts]\nbogus = 1\n", r"\[contracts\]: unknown key bogus"),
        ('[adr_trace]\nsince = "2026-12-18"\n', "since must be a date"),
        ("[adr_trace]\nbogus = 1\n", r"\[adr_trace\]: unknown key bogus"),
    ],
)
def test_contracts_and_adr_trace_rejects(
    tmp_path: Path, text: str, message: str
) -> None:
    write(tmp_path, text)
    with pytest.raises(ConfigError, match=message):
        load_config(tmp_path)


def test_config_loads_without_the_reuse_check() -> None:
    """Parsing lives in the config module, so config never imports reuse."""
    library = Path(__file__).resolve().parents[1] / "scripts" / "lib"
    loaded = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, agent_practice_sprawl.config; print(*sys.modules)",
        ],
        cwd=library,
        capture_output=True,
        check=True,
        text=True,
    ).stdout.split()
    assert "agent_practice_sprawl.config" in loaded
    assert not [m for m in loaded if m.startswith("agent_practice_sprawl.reuse.")]
