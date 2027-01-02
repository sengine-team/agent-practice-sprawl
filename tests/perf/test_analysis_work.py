"""Deterministic work-count tests for real sprawl analysis and caching paths."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

import analysis_work
from agent_practice_sprawl.portfolio.tools.scancache import ScanCache
from analysis_work import (
    MODULE_FILE_COUNT,
    PACKAGES,
    SOURCE_FILE_COUNT,
    measure,
)

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_analysis_work_observes_cold_work_and_zero_warm_rescans() -> None:
    counts = measure()
    assert counts["scancode.cold.batches"] == 1
    assert counts["scancode.cold.files"] == SOURCE_FILE_COUNT
    assert counts["scancode.cold.blob_reads"] == SOURCE_FILE_COUNT
    assert counts["scancode.warm.batches"] == 0
    assert counts["scancode.warm.files"] == 0
    assert counts["scancode.edit.batches"] == 1
    assert counts["scancode.edit.files"] == 1
    assert counts["module_cache.cold.glob_compiles"] == PACKAGES
    assert counts["module_cache.cold.matches"] == 60
    assert counts["module_cache.warm.glob_compiles"] == 0
    assert counts["module_cache.warm.matches"] == 0
    assert counts["ast.ruff_handlers.parses"] == MODULE_FILE_COUNT
    assert counts["ast.trivial_inits.parses"] == PACKAGES
    assert counts["reads.explained.files"] == MODULE_FILE_COUNT


def test_disabling_scancode_cache_trips_warm_rescan_counter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    sh_repo = tmp_path / "sh_repo"
    state = tmp_path / "state"
    repo.mkdir()
    sh_repo.mkdir()
    state.mkdir()
    analysis_work._seed_mini_repo(repo, sh_repo)
    monkeypatch.setattr(ScanCache, "wanted", lambda _self, _sha: True)
    counts: Counter[str] = Counter()
    analysis_work._measure_scancode_cache(repo, state, counts)
    assert counts["scancode.warm.batches"] == 1
    assert counts["scancode.warm.files"] == SOURCE_FILE_COUNT
