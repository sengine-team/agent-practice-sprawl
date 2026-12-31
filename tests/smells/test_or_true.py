"""Which ``|| true`` places count, and in which files they are looked for."""

from __future__ import annotations

import os
import shutil
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.checks.code_sources import astgrep_source
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.checks.smell_sources import smells_astgrep_source
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.readers.astgrep import ASTGREP_ENV
from agent_practice_sprawl.readers.capabilities import RULES_DIR
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.smells import ASTGREP_SOURCE
from agent_practice_sprawl.smells.catalogue import load_catalogue

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


def smells(root: Path, name: str, text: str) -> dict[str, dict[str, int]]:
    (root / name).write_text(text, encoding="utf-8")
    cfg = parse_config("")
    shared = SharedInputs(files=[name], test_files=[], functions=[])
    shared.catalogue = load_catalogue(RULES_DIR / "smells/catalogue.toml", cfg)
    assert not isinstance(astgrep_source(root, cfg, shared), ToolResult)
    assert not isinstance(smells_astgrep_source(root, cfg, shared), ToolResult)
    return {key: ids for key, ids in shared.smells[ASTGREP_SOURCE].items() if ids}


@pytest.mark.parametrize(
    "text",
    [
        "stop_it || true # may fail: the next run tries again\n",
        'n="$(grep -c x f || true)" # may fail: grep exits 1 on a count of 0\n',
        "if a; then stop_it || true; fi # May fail: it is often gone.\n",
        "# may fail: the folder is often missing\nrm $x || true\n",
        "# Clear the folder.\n# may fail: an earlier run\n# may have removed it\n# shellcheck disable=SC2086\nrm $x || true\n",
    ],
)
def test_a_failure_with_its_reason_beside_it_is_no_finding(
    tmp_path: Path, text: str
) -> None:
    assert "smell-or-true" not in smells(tmp_path, "a.sh", text)


@pytest.mark.parametrize(
    "text",
    [
        "stop_it || true\n",
        "stop_it || true # may fail: ignore\n",
        "stop_it || true # may fail\n",
        "stop_it || true # may fail: TODO fix this later\n",
        "stop_it || true # TODO fix this later\n",
        "stop_it || true # remove the file\n",
        "stop_it || true # The next run tries again.\n",
        "# List the files that are not present.\nstop_it || true\n",
        "# The folder may be missing.\nstop_it || true\n",
        "# may fail: the folder is often missing\n\nstop_it || true\n",
        "stop_it || true\n# may fail: the folder is often missing\n",
        'stop_it || true; echo "a # may fail: b c d"\n',
    ],
)
def test_a_failure_with_no_marked_reason_is_still_a_finding(
    tmp_path: Path, text: str
) -> None:
    assert smells(tmp_path, "a.sh", text)["smell-or-true"] == {"a.sh::<module>": 1}


@pytest.mark.parametrize("first", ["#!/bin/sh", "#!/usr/bin/env bash"])
def test_a_shell_script_with_no_suffix_is_read(tmp_path: Path, first: str) -> None:
    found = smells(tmp_path, "deploy", f"{first}\nstop_it || true\n")
    assert found["smell-or-true"] == {"deploy::<module>": 1}


def test_a_suffixless_file_that_is_not_shell_is_left_alone(tmp_path: Path) -> None:
    assert smells(tmp_path, "notes", "stop_it || true\n") == {}
    assert smells(tmp_path, "tool", "#!/usr/bin/env python3\nx = 1\n") == {}
