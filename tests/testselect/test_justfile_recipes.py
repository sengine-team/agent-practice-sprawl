"""The justfile's test-selection recipes label and propagate selector results."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable

JUSTFILE = Path(__file__).resolve().parents[2] / "justfile"

pytestmark = pytest.mark.skipif(
    shutil.which("just") is None,
    reason="needs just",
)

SELECTOR = """\
#!/usr/bin/env bash
if [ -n "${STUB_FAIL:-}" ]; then echo 'selector broke' >&2; exit 3; fi
exit 0
"""
PASSTHROUGH = '#!/usr/bin/env bash\nexec "$@"\n'
UV = '#!/usr/bin/env bash\nprintf "%s\\n" "$*" >>"$UV_LOG"\n'


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def repo(git_repo: Callable[[dict[str, str]], Path], tmp_path: Path) -> Path:
    root = git_repo({"tests/core/test_a.py": "", "tests/other/test_b.py": ""})
    shutil.copy(JUSTFILE, root / "justfile")
    _write(root / "scripts" / "agent-practice-sprawl", SELECTOR)
    _write(root / "scripts" / "with-build-scratch", PASSTHROUGH)
    _write(tmp_path / "bin" / "uv", UV)
    return root


def _just(
    root: Path, tmp_path: Path, *args: str, **env: str
) -> subprocess.CompletedProcess[str]:
    merged = {
        **os.environ,
        "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "UV_LOG": str(tmp_path / "uv.log"),
        "XDG_RUNTIME_DIR": str(tmp_path),
        "TEST_AGREEMENT_LOG": str(tmp_path / "agree.tsv"),
        **env,
    }
    return subprocess.run(
        ["just", *args],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        env=merged,
    )


def test_agreement_stops_when_the_selector_fails(repo: Path, tmp_path: Path) -> None:
    done = _just(repo, tmp_path, "test-agreement", "HEAD", STUB_FAIL="1")
    assert done.returncode != 0
    assert "selector broke" in done.stderr
    assert not (tmp_path / "agree.tsv").exists()
    assert not (tmp_path / "uv.log").exists()


def test_agreement_labels_an_empty_selection_full(repo: Path, tmp_path: Path) -> None:
    done = _just(repo, tmp_path, "test-agreement", "HEAD")
    assert done.returncode == 0, done.stderr
    row = (tmp_path / "agree.tsv").read_text(encoding="utf-8").splitlines()[1]
    assert row.split("\t")[3:] == ["full", "0", "pass", "pass", "yes"]


def test_changed_stops_when_the_selector_fails(repo: Path, tmp_path: Path) -> None:
    done = _just(repo, tmp_path, "test-changed", "HEAD", STUB_FAIL="1")
    assert done.returncode != 0
    assert "selector broke" in done.stderr
    assert not (tmp_path / "uv.log").exists()


def test_changed_runs_all_tests_on_empty_selection(repo: Path, tmp_path: Path) -> None:
    done = _just(repo, tmp_path, "test-changed", "HEAD")
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "uv.log").read_text(encoding="utf-8").splitlines() == [
        "run pytest -q tests"
    ]
