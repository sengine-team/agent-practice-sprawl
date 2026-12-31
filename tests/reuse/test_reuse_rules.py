"""Hand-written helpers the standard library covers (plan 5, Task 1)."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import pytest
from agent_practice_sprawl.baseline import Baseline, Entry
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.checks.registry import REGISTRY
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.ratchet.carry import follow_moves
from agent_practice_sprawl.readers.astgrep import ASTGREP_ENV, SGCONFIG, run_astgrep
from agent_practice_sprawl.readers.capabilities import RULES_DIR
from agent_practice_sprawl.readers.functions import FunctionMetric
from agent_practice_sprawl.readers.matches import Match
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.records import Measurement
from agent_practice_sprawl.reuse.reimplementation import (
    REIMPLEMENTATION,
    purpose_of,
    reimplementation_detail,
    reimplementations,
)
from agent_practice_sprawl.sidecar import ConfigError

SAMPLE = Path(__file__).parents[1] / "fixtures" / "purpose-sample"
PURPOSE_SGCONFIG = RULES_DIR / "purpose" / "sgconfig.yml"
RULE_DIR = RULES_DIR / "purpose" / "rules"

ast_grep_needed = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


PURPOSES = (
    "json-io",
    "atomic-write",
    "file-hash",
    "backoff",
    "argv-parse",
    "path-contain",
    "codec",
    "toml-yaml-parse",
    "date-parse",
)
# rule id -> the 1-based lines of its hits in the fixture file for its language.
HITS: dict[str, tuple[str, tuple[int, ...]]] = {
    "purpose-atomic-write": ("src/hits.py", (13, 19, 25)),
    "purpose-json-io": ("src/hits.py", (32,)),
    "purpose-file-hash": ("src/hits.py", (37,)),
    "purpose-backoff": ("src/hits.py", (45,)),
    "purpose-argv-parse": ("src/hits.py", (56,)),
    "purpose-path-contain": ("src/hits.py", (64, 87, 92)),
    "purpose-codec": ("src/hits.py", (68,)),
    "purpose-toml-yaml-parse": ("src/hits.py", (72,)),
    "purpose-date-parse": ("src/hits.py", (82,)),
    "purpose-atomic-write-ts": ("src/hits.ts", (4,)),
    "purpose-json-io-ts": ("src/hits.ts", (9,)),
    "purpose-file-hash-ts": ("src/hits.ts", (13,)),
    "purpose-atomic-write-rust": ("src/hits.rs", (4,)),
}


def cfg_of(extra: str = "") -> Config:
    return parse_config(
        '[growth]\ntests = ["tests/**"]\nvendor = ["vendor/**"]\n' + extra
    )


def scan(config: Path) -> list[Match]:
    found = run_astgrep(
        SAMPLE, ["src/hits.py", "src/hits.ts", "src/hits.rs", "src/misses.py"], config
    )
    assert not isinstance(found, ToolResult), found
    return found


def function(path: str, name: str, line: int, end: int) -> FunctionMetric:
    return FunctionMetric(path, name, 1, end - line, line, end)


def match(rule: str, path: str, line: int) -> Match:
    return Match(rule, path, line, {})


# --- the rules ------------------------------------------------------------------


def test_every_purpose_has_a_python_rule() -> None:
    ids = {
        m.group(1)
        for f in RULE_DIR.glob("*-python.yml")
        for m in re.finditer(
            r"^id: (\S+)$", f.read_text(encoding="utf-8"), re.MULTILINE
        )
    }
    assert ids == {f"purpose-{p}" for p in PURPOSES} | {"recommended-json-io"}


@ast_grep_needed
@pytest.mark.parametrize("rule", sorted(HITS))
def test_each_purpose_rule_hits_fixture(rule: str) -> None:
    path, lines = HITS[rule]
    found = sorted((m.path, m.line) for m in scan(PURPOSE_SGCONFIG) if m.rule == rule)
    assert found == [(path, line) for line in lines]


@ast_grep_needed
def test_str_replace_not_atomic_write() -> None:
    assert [m for m in scan(PURPOSE_SGCONFIG) if m.path == "src/misses.py"] == []


@ast_grep_needed
def test_the_utilities_atomic_write_is_exempt_only_through_utilities() -> None:
    found = run_astgrep(SAMPLE, ["utils/atomic.py"], PURPOSE_SGCONFIG)
    assert not isinstance(found, ToolResult), found
    assert [(m.rule, m.line) for m in found] == [(ATOMIC, 8)]
    funcs = [function("utils/atomic.py", "write_atomic", 8, 11)]
    assert reimplementations(found, cfg_of(), funcs) == {
        "utils/atomic.py::write_atomic#atomic-write": 1
    }
    utilities = cfg_of('[reuse]\nutilities = ["utils"]\n')
    assert reimplementations(found, utilities, funcs) == {}


@ast_grep_needed
def test_json_read_inside_a_40_line_function_is_not_counted() -> None:
    found = run_astgrep(SAMPLE, ["src/long_json.py"], PURPOSE_SGCONFIG)
    assert not isinstance(found, ToolResult), found
    assert {(m.rule, m.line) for m in found} == {
        ("purpose-json-io", 7),
        ("recommended-json-io", 7),
    }
    long = [function("src/long_json.py", "load_report", 7, 46)]
    assert reimplementations(found, cfg_of(), long) == {}


@ast_grep_needed
def test_the_check_scan_loads_the_purpose_rules() -> None:
    rules = {m.rule for m in scan(SGCONFIG) if m.rule.startswith("purpose-")}
    assert rules == set(HITS)


def test_rule_ids_map_to_a_purpose() -> None:
    assert purpose_of("purpose-atomic-write") == "atomic-write"
    assert purpose_of("purpose-atomic-write-ts") == "atomic-write"
    assert purpose_of("purpose-file-hash-rust") == "file-hash"
    assert purpose_of("import-python") is None


# --- the finding -----------------------------------------------------------------

FUNCS = [
    function("src/a.py", "write", 3, 9),
    function("src/a.py", "outer", 12, 30),
    function("src/a.py", "inner", 15, 20),
    function("utils/a.py", "write", 3, 9),
    function("vendor/a.py", "write", 3, 9),
    function("tests/test_a.py", "write", 3, 9),
]
ATOMIC = "purpose-atomic-write"


def test_match_belongs_to_the_enclosing_function() -> None:
    found = reimplementations(
        [match(ATOMIC, "src/a.py", 3), match("purpose-codec", "src/a.py", 15)],
        cfg_of(),
        FUNCS,
    )
    assert found == {
        "src/a.py::write#atomic-write": 1,
        "src/a.py::inner#codec": 1,
    }


def test_only_functions_of_at_most_25_lines_count() -> None:
    funcs = [
        function("src/a.py", "small", 3, 27),
        function("src/a.py", "large", 30, 55),
    ]
    found = reimplementations(
        [match(ATOMIC, "src/a.py", 3), match(ATOMIC, "src/a.py", 30)], cfg_of(), funcs
    )
    assert found == {"src/a.py::small#atomic-write": 1}


def test_two_matches_in_one_function_count_twice() -> None:
    found = reimplementations(
        [match(ATOMIC, "src/a.py", 3), match(ATOMIC, "src/a.py", 4)], cfg_of(), FUNCS
    )
    assert found == {"src/a.py::write#atomic-write": 2}


def test_other_rules_and_unknown_functions() -> None:
    found = reimplementations(
        [match("import-python", "src/a.py", 3), match(ATOMIC, "src/b.py", 1)],
        cfg_of(),
        FUNCS,
    )
    assert found == {"src/b.py::<module>#atomic-write": 1}


def test_utilities_module_exempt() -> None:
    everywhere = [
        match(ATOMIC, path, 3)
        for path in ("src/a.py", "utils/a.py", "vendor/a.py", "tests/test_a.py")
    ]
    assert list(reimplementations(everywhere, cfg_of(), FUNCS)) == [
        "src/a.py::write#atomic-write",
        "utils/a.py::write#atomic-write",
    ]
    cfg = cfg_of('[reuse]\nutilities = ["utils/**"]\n')
    assert list(reimplementations(everywhere, cfg, FUNCS)) == [
        "src/a.py::write#atomic-write"
    ]


def test_utilities_folder_or_file_name_is_enough() -> None:
    hits = [match(ATOMIC, "utils/a.py", 3), match(ATOMIC, "src/io.py", 3)]
    funcs = [function("src/io.py", "write", 3, 9), *FUNCS]
    for entry in ("utils", "utils/", "./utils/", "src/io.py", "./src/io.py"):
        cfg = cfg_of(f'[reuse]\nutilities = ["{entry}"]\n')
        assert len(reimplementations(hits, cfg, funcs)) == 1


def test_utilities_must_be_a_list_of_strings() -> None:
    with pytest.raises(ConfigError, match="utilities"):
        cfg_of("[reuse]\nutilities = 3\n")
    with pytest.raises(ConfigError, match="unknown key"):
        cfg_of("[reuse]\nfolder = []\n")


def measured(counts: dict[str, int]) -> Measurement:
    return Measurement(
        module_lines={},
        counts={REIMPLEMENTATION: counts},
        extra={},
        large_files={},
        unavailable={},
        sections_by_source={"reuse": [REIMPLEMENTATION]},
    )


def test_new_reimplementation_is_reported_known_one_passes() -> None:
    known = "src/a.py::write#atomic-write"
    new = "src/a.py::inner#codec"
    baseline = Baseline(sections={REIMPLEMENTATION: {known: Entry(1)}})
    found = compare(measured({known: 1, new: 1}), baseline, cfg_of())
    assert [(f.kind, f.identity, f.severity) for f in found] == [
        (REIMPLEMENTATION, new, "warn")
    ]
    assert compare(measured({known: 1}), baseline, cfg_of()) == []


def test_finding_detail_names_the_utilities_module() -> None:
    detail = "Hand-written atomic write. Use the standard library or {}, or record why with accept."
    ident = "src/a.py::write#atomic-write"
    assert reimplementation_detail(ident, cfg_of()) == detail.format(
        "a shared utilities module"
    )
    cfg = cfg_of('[reuse]\nutilities = ["src/util", "lib/**"]\n')
    assert reimplementation_detail(ident, cfg) == detail.format("src/util, lib/**")


def test_reuse_source_is_registered_and_reads_the_shared_scan() -> None:
    source = next(s for s in REGISTRY if s.name == "reuse")
    assert source.sections == (REIMPLEMENTATION, "fork-or-upstream")
    assert source.cost == "fast"
    assert set(source.requires) == {"astgrep", "lizard"}
    shared = SharedInputs(files=[], test_files=[])
    shared.matches = [match(ATOMIC, "src/a.py", 3)]
    shared.functions = FUNCS
    result = source.run(SAMPLE, cfg_of(), shared)
    assert not isinstance(result, ToolResult)
    assert result.counts == {
        REIMPLEMENTATION: {"src/a.py::write#atomic-write": 1},
        "fork-or-upstream": {},
    }


def test_file_rename_carries_the_entry_over() -> None:
    old, new = "src/a.py::write#atomic-write", "src/b.py::write#atomic-write"
    baseline = Baseline(sections={REIMPLEMENTATION: {old: Entry(1)}})
    moved = follow_moves(baseline, measured({new: 1}), {"src/a.py": "src/b.py"})
    assert list(moved.sections[REIMPLEMENTATION]) == [new]
    assert compare(measured({new: 1}), moved, cfg_of()) == []


def test_split_file_carries_the_entry_to_the_moved_function() -> None:
    old, new = "src/a.py::write#atomic-write", "src/b.py::write#atomic-write"
    baseline = Baseline(sections={REIMPLEMENTATION: {old: Entry(1)}})
    moved = follow_moves(baseline, measured({new: 1}), {})
    assert list(moved.sections[REIMPLEMENTATION]) == [new]
