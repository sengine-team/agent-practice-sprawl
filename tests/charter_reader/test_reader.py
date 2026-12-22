from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.charter_reader import (
    CharterError,
    read_charter,
    reading_order,
)
from agent_practice_sprawl.config import load_config

if TYPE_CHECKING:
    from pathlib import Path

CHARTER = """---
surface: "cli: agent-practice-sprawl"
parent: ""
applies_to:
  - agent-practice-sprawl
reference: "agent-practice-sprawl check --json"
enforced_by:
  - tests/test_cli.py
---

# CLI surface charter
"""

APP = """---
surface: "cli: app"
parent: ""
applies_to:
  - agent-practice-sprawl
reference: "agent-practice-sprawl --help"
enforced_by: review
---

# App charter
"""


def write_repo(root: Path, *, module_parent: str, charter: str = CHARTER) -> None:
    (root / "docs" / "charters").mkdir(parents=True)
    (root / "docs" / "charters" / "cli.md").write_text(charter)
    (root / "agent-practice-sprawl.toml").write_text(
        "[growth]\n"
        '[layers]\norder = ["surface", "domain"]\n'
        "[[module]]\n"
        'name = "cli"\n'
        'paths = ["src/cli/**"]\n'
        "budget_lines = 10\n"
        'reason = "r"\n'
        'owns = "CLI."\n'
        'layer = "surface"\n'
        f'parent = "{module_parent}"\n'
    )


def test_read_charter_parses_fixed_keys(tmp_path: Path) -> None:
    path = tmp_path / "cli.md"
    path.write_text(CHARTER)
    charter = read_charter(path)
    assert charter.surface == "cli: agent-practice-sprawl"
    assert charter.parent == ""
    assert charter.applies_to == ("agent-practice-sprawl",)
    assert charter.reference == "agent-practice-sprawl check --json"
    assert charter.enforced_by == ("tests/test_cli.py",)


def test_read_charter_accepts_review_enforced_by(tmp_path: Path) -> None:
    path = tmp_path / "cli.md"
    path.write_text(
        CHARTER.replace(
            "enforced_by:\n  - tests/test_cli.py\n", "enforced_by: review\n"
        )
    )
    charter = read_charter(path)
    assert charter.enforced_by == ("review",)


def test_read_charter_rejects_missing_surface(tmp_path: Path) -> None:
    path = tmp_path / "cli.md"
    path.write_text(CHARTER.replace('surface: "cli: agent-practice-sprawl"\n', ""))
    with pytest.raises(CharterError, match="surface"):
        read_charter(path)


def test_reading_order_stops_at_empty_parent(tmp_path: Path) -> None:
    write_repo(tmp_path, module_parent="docs/charters/cli.md")
    cfg = load_config(tmp_path)
    steps = reading_order(cfg, "cli", tmp_path)
    assert [step.kind for step in steps] == ["module", "layer", "surface"]
    assert steps[0].name == "cli"
    assert steps[1].name == "surface"
    assert steps[2].path == "docs/charters/cli.md"


def test_reading_order_reads_app_charter_then_stops(tmp_path: Path) -> None:
    write_repo(
        tmp_path,
        module_parent="docs/charters/cli.md",
        charter=CHARTER.replace('parent: ""\n', 'parent: "docs/charters/app.md"\n'),
    )
    (tmp_path / "docs" / "charters" / "app.md").write_text(APP)
    cfg = load_config(tmp_path)
    steps = reading_order(cfg, "cli", tmp_path)
    assert [step.kind for step in steps] == ["module", "layer", "surface", "app"]
    assert steps[3].path == "docs/charters/app.md"


def test_reading_order_without_parent_stops_after_layer(tmp_path: Path) -> None:
    write_repo(tmp_path, module_parent="")
    cfg = load_config(tmp_path)
    steps = reading_order(cfg, "cli", tmp_path)
    assert [step.kind for step in steps] == ["module", "layer"]


def test_read_charter_rejects_empty_applies_to(tmp_path: Path) -> None:
    path = tmp_path / "cli.md"
    path.write_text(
        CHARTER.replace("applies_to:\n  - agent-practice-sprawl\n", "applies_to: []\n")
    )
    with pytest.raises(CharterError, match="applies_to"):
        read_charter(path)


def test_read_charter_rejects_non_utf8(tmp_path: Path) -> None:
    path = tmp_path / "cli.md"
    path.write_bytes(b"\xff\xfe not utf-8")
    with pytest.raises(CharterError, match="cannot read charter"):
        read_charter(path)


def test_parent_rejects_escape(tmp_path: Path) -> None:
    write_repo(tmp_path, module_parent="../outside.md")
    cfg = load_config(tmp_path)
    with pytest.raises(CharterError, match="repo-relative"):
        reading_order(cfg, "cli", tmp_path)
