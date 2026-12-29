from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.config import load_config
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from pathlib import Path


def write(root: Path, text: str) -> None:
    (root / "agent-practice-sprawl.toml").write_text(text)


def module(name: str, extra: str = "") -> str:
    return (
        f'[[module]]\nname = "{name}"\npaths = ["src/{name}/**"]\n'
        f'budget_lines = 10\nreason = "r"\nowns = "The {name} job."\n{extra}'
    )


def test_parent_path_is_kept(tmp_path: Path) -> None:
    write(
        tmp_path,
        "[growth]\n"
        + module("cli", 'parent = "docs/charters/cli.md"\n')
        + module("core", 'parent = ""\n'),
    )
    cfg = load_config(tmp_path)
    by_name = {item.name: item for item in cfg.modules}
    assert by_name["cli"].parent == "docs/charters/cli.md"
    assert by_name["core"].parent == ""


def test_missing_parent_is_none(tmp_path: Path) -> None:
    write(tmp_path, "[growth]\n" + module("cli"))
    cfg = load_config(tmp_path)
    assert cfg.modules[0].parent is None


def test_parent_must_be_a_string(tmp_path: Path) -> None:
    write(tmp_path, "[growth]\n" + module("cli", "parent = 1\n"))
    with pytest.raises(ConfigError, match="parent must be a string"):
        load_config(tmp_path)


def test_charterless_module_rejects_parent(tmp_path: Path) -> None:
    write(
        tmp_path,
        '[growth]\n[[module]]\nname = "tests"\npaths = ["tests/**"]\n'
        'budget_lines = 0\nreason = "r"\nparent = "docs/charters/cli.md"\n',
    )
    with pytest.raises(ConfigError, match="takes no charter"):
        load_config(tmp_path)
