"""The tool root is this checkout, which holds the rules and scripts/agent-practice-sprawl."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from agent_practice_sprawl.root import SHIM, TOOL_ROOT, resolve_command

if TYPE_CHECKING:
    import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_tool_root_is_the_checkout() -> None:
    assert TOOL_ROOT == ROOT
    assert (TOOL_ROOT / "rules" / "licenses.toml").is_file()
    assert (TOOL_ROOT / "tools" / "grimp_dump.py").is_file()
    assert SHIM == ROOT / "scripts" / "agent-practice-sprawl"
    assert SHIM.is_file()


def test_missing_shim_uses_a_real_console_script_or_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "pkg"
    root.mkdir()
    script = tmp_path / "bin" / "agent-practice-sprawl"
    script.parent.mkdir()
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    relative = Path("bin/agent-practice-sprawl")
    assert resolve_command(root, relative, None) == script.resolve()
    assert resolve_command(root, Path("pytest"), str(script)) == script
    bare = resolve_command(root, Path("pytest"), None)
    assert bare == Path("agent-practice-sprawl")
    assert bare != root / "scripts" / "agent-practice-sprawl"
