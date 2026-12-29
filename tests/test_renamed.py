"""Agent Practice Sprawl uses the migrated files and command names."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import load_baseline
from agent_practice_sprawl.config import load_config
from agent_practice_sprawl.portfolio.head_configs import head_agent_practice_sprawl_toml
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from collections.abc import Callable

PLUGIN = Path(__file__).resolve().parents[1]
CONFIG = '[growth]\nmode = "observe"\n'


@pytest.mark.parametrize("name", ["agentic-sprawl.toml", "sprawl.toml", "growth.toml"])
def test_old_live_config_requires_a_move(
    name: str, git_repo: Callable[[dict[str, str]], Path]
) -> None:
    root = git_repo({name: CONFIG})
    with pytest.raises(ConfigError, match=r"agent-practice-sprawl\.toml"):
        load_config(root)
    assert head_agent_practice_sprawl_toml(root) is None
    (root / name).rename(root / "agent-practice-sprawl.toml")
    assert load_config(root).mode == "observe"


def test_moved_baseline_preserves_its_entries(tmp_path: Path) -> None:
    old = tmp_path / ".agentic-sprawl"
    old.mkdir()
    (old / "baseline.json").write_text(
        json.dumps(
            {"version": 1, "sections": {"functions": {"src.py::check": {"value": 15}}}}
        ),
        encoding="utf-8",
    )
    assert load_baseline(tmp_path).sections == {}
    old.rename(tmp_path / ".agent-practice-sprawl")
    assert load_baseline(tmp_path).sections["functions"]["src.py::check"].value == 15


def test_checkout_only_ships_the_canonical_cli() -> None:
    scripts = PLUGIN / "scripts"
    assert (scripts / "agent-practice-sprawl").is_file()
    assert not (scripts / "agentic-sprawl").exists()
    assert not (scripts / "growth-check").exists()
