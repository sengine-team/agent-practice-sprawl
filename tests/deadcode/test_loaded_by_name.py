"""A dependency loaded with ``import_module`` is used."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.deadcode.dynamic import without_loaded

if TYPE_CHECKING:
    from pathlib import Path

UNUSED = Counter({"pyproject.toml::sentence-transformers": 1})


@pytest.mark.parametrize(
    ("source", "used"),
    [
        ('m = importlib.import_module("sentence_transformers")', True),
        ('m = import_module("sentence_transformers.util")', True),
        ('m = __import__("sentence_transformers")', True),
        ("m = import_module(name)", False),
        ('m = import_module("sentence")', False),
        ('m = import_module("." + "sentence_transformers")', False),
        ('# import_module("sentence_transformers")', False),
        ('log("sentence_transformers")', False),
        ("def broken(:", False),
    ],
)
def test_only_a_literal_load_counts_as_use(
    tmp_path: Path, source: str, used: bool
) -> None:
    (tmp_path / "a.py").write_text(source, encoding="utf-8")
    left = without_loaded(UNUSED, tmp_path, ["a.py", "gone.py"])
    assert left == ({} if used else UNUSED)
