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
        "stop_it || true # The next run tries again.\n",
        'n="$(grep -c x f || true)" # grep exits 1 on a count of 0.\n',
        "if a; then stop_it || true; fi # It may be gone.\n",
        "# grep exits 1 when nothing matches.\nn=$(grep -c x f || true)\n",
        "# A failed body must not block the host,\n# so go on.\nrun_it || true\n",
        "# Its unit may be gone already.\nstop_it || true\n",
        "# The folder may be missing.\n# shellcheck disable=SC2086\nrm $x || true\n",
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
        "stop_it || true # ignore\n",
        "stop_it || true # shellcheck disable=SC2086 disable=SC2154\n",
        "# Stop the old service first.\nstop_it || true\n",
        "# shellcheck disable=SC2086 # ignored: one word\nstop_it $x || true\n",
        "# The folder may be missing.\n\nstop_it || true\n",
        "# Show the status of each service.\nstop_it || true\n",
        "# Remove the optional cache folder.\nstop_it || true\n",
        "# List failed units and their errors.\nstop_it || true\n",
        "# Install the missing packages, then exit.\nstop_it || true\n",
        "stop_it || true\n# The folder may be missing.\n",
        'stop_it || true; echo "a # b c d"\n',
    ],
)
def test_a_failure_with_no_reason_is_still_a_finding(tmp_path: Path, text: str) -> None:
    assert smells(tmp_path, "a.sh", text)["smell-or-true"] == {"a.sh::<module>": 1}


@pytest.mark.parametrize("first", ["#!/bin/sh", "#!/usr/bin/env bash"])
def test_a_shell_script_with_no_suffix_is_read(tmp_path: Path, first: str) -> None:
    found = smells(tmp_path, "deploy", f"{first}\nstop_it || true\n")
    assert found["smell-or-true"] == {"deploy::<module>": 1}


def test_a_suffixless_file_that_is_not_shell_is_left_alone(tmp_path: Path) -> None:
    assert smells(tmp_path, "notes", "stop_it || true\n") == {}
    assert smells(tmp_path, "tool", "#!/usr/bin/env python3\nx = 1\n") == {}
