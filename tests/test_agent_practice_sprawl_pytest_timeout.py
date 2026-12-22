"""The repo root pytest config must keep a per-test timeout."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

ROOT = Path(__file__).parents[1]


def test_root_config_sets_a_positive_timeout(
    request: pytest.FixtureRequest,
) -> None:
    assert Path(request.config.inipath).resolve() == (ROOT / "pyproject.toml").resolve()
    assert 0 < float(request.config.getini("timeout")) <= 600
    assert request.config.pluginmanager.hasplugin("timeout")


def test_timeout_marker_fails_a_sleeping_test(tmp_path: Path) -> None:
    inner = tmp_path / "test_inner.py"
    inner.write_text(
        "import time\n"
        "import pytest\n"
        "\n"
        "@pytest.mark.timeout(1)\n"
        "def test_sleeps() -> None:\n"
        "    time.sleep(30)\n",
        encoding="utf-8",
    )
    empty_cfg = tmp_path / "empty.ini"
    empty_cfg.write_text("[pytest]\n", encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            f"--basetemp={tmp_path / 'inner-base'}",
            "--rootdir",
            str(tmp_path),
            "-c",
            str(empty_cfg),
            str(inner),
        ],
        capture_output=True,
        cwd=tmp_path,
        env={k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"},
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 1, result.stdout
    assert "Timeout" in result.stdout
