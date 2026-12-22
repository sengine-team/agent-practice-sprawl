"""write-capability and write-ownership (plan 2026-12-18-owns-writes-toctou, U3)."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.lines import module_of
from agent_practice_sprawl.writes.check import (
    CAPABILITY,
    OWNERSHIP,
    write_detail,
    write_findings,
)
from agent_practice_sprawl.writes.sites import WriteSite

if TYPE_CHECKING:
    import pytest
    from agent_practice_sprawl.config import Config

TOML = """[growth]
mode = "observe"

[writes]
ignore_targets = ["fs:cache/**"]

[[module]]
name = "core"
paths = ["src/core/**"]
budget_lines = 100
reason = "r"
owns = "Keeps the baseline."
owns_writes = ["fs:.sprawl/**", "env:SPRAWL_*", "sql:runs"]

[[module]]
name = "records"
paths = ["src/records/**"]
budget_lines = 100
reason = "r"
owns = "Keeps run records."
owns_writes = ["fs:.sprawl/records/**"]

[[module]]
name = "cli"
paths = ["src/cli/**"]
budget_lines = 100
reason = "r"
owns_writes = ["fs"]

[[module]]
name = "tests"
paths = ["tests/**"]
budget_lines = 100
reason = "r"
"""
FILES = (
    "src/core/__init__.py",
    "src/core/state.py",
    "src/core/state.ts",
    "src/records/__init__.py",
    "src/cli/main.py",
    "src/cli/view.ts",
    "tests/test_x.py",
)


def _run(*sites: WriteSite) -> tuple[dict[str, int], dict[str, int], tuple[str, ...]]:
    found = write_findings(parse_config(TOML), list(sites), FILES, ("tests/test_x.py",))
    return found.counts[CAPABILITY], found.counts[OWNERSHIP], found.notes


def test_undeclared_kind_fires_write_capability() -> None:
    capability, _, _ = _run(
        WriteSite("src/records/__init__.py", 3, "env", "HOME"),
        WriteSite("src/records/__init__.py", 4, "env", "?"),
    )
    assert capability == {"records::env": 2}


def test_bare_kind_satisfies_write_capability_and_claims_nothing() -> None:
    capability, ownership, _ = _run(WriteSite("src/cli/main.py", 1, "fs", "out.txt"))
    assert capability == {}
    assert ownership == {}


def test_write_to_another_modules_claim_fires_write_ownership() -> None:
    capability, ownership, _ = _run(
        WriteSite("src/cli/main.py", 1, "fs", ".sprawl/baseline.json"),
        WriteSite("src/cli/main.py", 2, "fs", ".sprawl/baseline.json"),
        WriteSite("src/cli/main.py", 3, "env", "SPRAWL_HOME"),
    )
    assert ownership == {
        "cli -> core: fs:.sprawl/baseline.json": 2,
        "cli -> core: env:SPRAWL_HOME": 1,
    }
    assert capability == {"cli::env": 1}


def test_more_specific_glob_wins() -> None:
    _, ownership, _ = _run(
        WriteSite("src/core/state.py", 1, "fs", ".sprawl/records/r1.json"),
        WriteSite("src/records/__init__.py", 2, "fs", ".sprawl/records/r1.json"),
    )
    assert ownership == {"core -> records: fs:.sprawl/records/r1.json": 1}


def test_sql_claim_is_a_table_name() -> None:
    _, ownership, _ = _run(WriteSite("src/cli/main.py", 1, "sql", "runs"))
    assert ownership == {"cli -> core: sql:runs": 1}


def test_attr_write_across_modules_fires() -> None:
    _, ownership, _ = _run(
        WriteSite("src/cli/main.py", 1, "attr", "src.core.state"),
        WriteSite("src/cli/view.ts", 2, "attr", "src/core/state"),
        WriteSite("src/core/__init__.py", 3, "attr", "src.core.state"),
    )
    assert ownership == {
        "cli -> core: attr:src.core.state": 1,
        "cli -> core: attr:src/core/state": 1,
    }


def test_rust_static_write_is_judged_by_its_declaring_file() -> None:
    site = WriteSite(
        "src/cli/main.py", 1, "attr", "crate::state", defined="src/core/state.py"
    )
    own = replace(site, path="src/core/state.py")
    _, ownership, notes = _run(site, own)
    assert ownership == {"cli -> core: attr:crate::state": 1}
    assert notes == ()


def test_attr_owner_found_through_a_submodule_attribute() -> None:
    _, ownership, _ = _run(WriteSite("src/cli/main.py", 1, "attr", "src.core.state.X"))
    assert ownership == {"cli -> core: attr:src.core.state.X": 1}


def test_test_files_and_catch_all_modules_are_skipped() -> None:
    capability, ownership, _ = _run(
        WriteSite("tests/test_x.py", 1, "fs", ".sprawl/baseline.json"),
        WriteSite("tools/x.py", 1, "env", "SPRAWL_X"),
    )
    assert capability == {}
    assert ownership == {}


def test_ignore_targets_is_honored() -> None:
    _, ownership, _ = _run(WriteSite("src/cli/main.py", 1, "fs", "cache/a/b"))
    assert ownership == {}


def test_unresolved_targets_give_one_note_per_module() -> None:
    _, ownership, notes = _run(
        WriteSite("src/cli/main.py", 1, "fs", "?"),
        WriteSite("src/cli/main.py", 2, "fs", "?"),
        WriteSite("src/cli/main.py", 3, "attr", "engine::state"),
    )
    assert ownership == {}
    assert len(notes) == 1
    assert "cli" in notes[0]
    assert "3 write sites" in notes[0]


def test_write_findings_looks_up_each_writer_path_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []
    real = module_of

    def counted(cfg: Config, path: str) -> str:
        seen.append(path)
        return real(cfg, path)

    monkeypatch.setattr("agent_practice_sprawl.writes.check.module_of", counted)
    _run(
        WriteSite("src/cli/main.py", 1, "fs", "out.txt"),
        WriteSite("src/cli/main.py", 2, "env", "HOME"),
        WriteSite("src/cli/main.py", 3, "attr", "src.core.state"),
        WriteSite("src/cli/main.py", 4, "attr", "src.core.state"),
        WriteSite("src/records/__init__.py", 5, "sql", "runs"),
    )
    assert seen.count("src/cli/main.py") == 1
    assert seen.count("src/records/__init__.py") == 1
    assert seen.count("src/core/state.py") == 1


def test_detail_names_the_owner() -> None:
    cfg = parse_config(TOML)
    detail = write_detail(OWNERSHIP, "cli -> core: sql:runs", 1, "none", cfg)
    assert detail is not None
    assert "Keeps the baseline." in detail
    assert write_detail("other", "x", 1, "none", cfg) is None
    cap = write_detail(CAPABILITY, "records::env", 2, "none", cfg)
    assert cap is not None
    assert "owns_writes" in cap
