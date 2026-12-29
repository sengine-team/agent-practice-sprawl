"""Tests how a path is matched to the repo that owns it."""

from __future__ import annotations

from pathlib import Path

from agent_practice_sprawl.portfolio.reuse.links import _identity, _owner


def test_path_with_nul_byte_is_not_a_repo_path() -> None:
    assert _identity(Path("a\0b")) is None
    assert _owner(Path("a\0b"), {(1, 2): "beta"}) is None
