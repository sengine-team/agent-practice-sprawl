from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline, Entry
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.checks.registry import adr_trace_source
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.commands.report import info_notes
from agent_practice_sprawl.config import load_config
from agent_practice_sprawl.decisions.trace import (
    ADR_EDITS,
    ADR_NOTE_KEY,
    ADR_TRACE,
    EDIT_KIND,
)
from agent_practice_sprawl.records import Measurement

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from agent_practice_sprawl.records import SourceResult

TOML = '[growth]\nmode = "observe"\n'
REC = "docs/adr/0001-use-x.md"


def record(enforced: str) -> str:
    return (
        f"---\nstatus: accepted\ndate: 2026-12-02\napplies_to: [src/**]\n"
        f"enforced_by: [{enforced}]\n---\n\n# Use x\n"
    )


def edited(
    git_repo: Callable[[dict[str, str]], Path], enforced: str
) -> tuple[Path, SourceResult]:
    root = git_repo(
        {
            "agent-practice-sprawl.toml": TOML,
            "src/a.py": "x = 1\n",
            "docs/notes.md": "notes\n",
            REC: record(enforced),
        }
    )
    (root / "src/a.py").write_text("x = 2\n", encoding="utf-8")
    (root / "src/new.py").write_text("y = 1\n", encoding="utf-8")
    (root / "docs/notes.md").write_text("more\n", encoding="utf-8")
    shared = SharedInputs(files=[], test_files=[])
    return root, adr_trace_source(root, load_config(root), shared)


@pytest.mark.parametrize("enforced", ["", "manual:review"])
def test_governed_edit_without_a_check_fires(
    git_repo: Callable[[dict[str, str]], Path], enforced: str
) -> None:
    root, result = edited(git_repo, enforced)
    edits = result.extra[ADR_EDITS]
    assert isinstance(edits, dict)
    assert sorted(edits) == [f"{REC}::src/a.py", f"{REC}::src/new.py"]
    cfg = load_config(root)
    found = [
        f
        for f in compare(measured(result), Baseline(sections={}), cfg)
        if f.kind == EDIT_KIND
    ]
    assert [f.severity for f in found] == ["warn", "warn"]
    assert "add an enforced_by id" in found[0].detail


def test_section_check_silences_the_edit(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    _root, result = edited(git_repo, "section:adr-trace")
    assert result.extra[ADR_EDITS] == {}


def test_note_lists_governing_records(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    _root, result = edited(git_repo, "section:adr-trace")
    note = result.extra[ADR_NOTE_KEY]
    assert note == (
        f"adr-trace: decisions govern changed files: src/a.py <- {REC}; "
        f"src/new.py <- {REC}"
    )
    assert note in info_notes(measured(result))


def measured(result: SourceResult) -> Measurement:
    return Measurement(
        module_lines={},
        counts=result.counts,
        extra=result.extra,
        large_files={},
        unavailable={},
        sections_by_source={"adr-trace": [ADR_TRACE]},
    )


FAIL = TOML + '\n[sections.adr-trace]\nseverity = "fail"\n'
UNTRACED = "---\nstatus: accepted\ndate: 2026-12-02\n---\n\n# Use x\n"
EXPECTED = [f"{REC}::no applies_to", f"{REC}::no enforced_by"]


def untraced(
    git_repo: Callable[[dict[str, str]], Path], toml: str
) -> tuple[Path, SourceResult]:
    root = git_repo({"agent-practice-sprawl.toml": toml, REC: UNTRACED})
    shared = SharedInputs(files=[], test_files=[])
    return root, adr_trace_source(root, load_config(root), shared)


@pytest.mark.parametrize(("toml", "severity"), [(TOML, "warn"), (FAIL, "fail")])
def test_section_severity_sets_the_finding(
    git_repo: Callable[[dict[str, str]], Path], toml: str, severity: str
) -> None:
    root, result = untraced(git_repo, toml)
    empty = Baseline(sections={ADR_TRACE: {}})
    found = [
        f
        for f in compare(measured(result), empty, load_config(root))
        if f.kind == ADR_TRACE
    ]
    assert sorted(f.identity for f in found) == EXPECTED
    assert {f.severity for f in found} == {severity}


def test_baselined_problem_does_not_fail(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root, result = untraced(git_repo, FAIL)
    known = Baseline(sections={ADR_TRACE: {ident: Entry(1) for ident in EXPECTED}})
    found = compare(measured(result), known, load_config(root))
    assert [f for f in found if f.kind == ADR_TRACE] == []
