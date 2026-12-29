"""A baseline from an older package detection rule upgrades without a flood."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from agent_practice_sprawl.baseline import BASELINE_PATH, load_baseline
from agent_practice_sprawl.checks import code_sources
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.readers.graph import GRAPH_RULE
from agent_practice_sprawl.readers.package_coverage import PythonPackages

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    import pytest

FAKE_TOOL = Path(__file__).parent / "fixtures" / "fake_tool.py"
PKG = "plugins/a/scripts/apkg"
FILES = {
    f"{PKG}/__init__.py": "",
    f"{PKG}/x.py": "from apkg import y\nfrom apkg import z\n",
    f"{PKG}/y.py": "VALUE = 1\n",
    f"{PKG}/z.py": "VALUE = 2\n",
}
AGENT_PRACTICE_SPRAWL_TOML = f"""[growth]
mode = "enforce"

[[module]]
name = "x"
paths = ["{PKG}/x.py"]
budget_lines = 100
reason = "test"
owns = "test code"

[[module]]
name = "lib"
paths = ["{PKG}/__init__.py", "{PKG}/y.py", "{PKG}/z.py"]
budget_lines = 100
reason = "test"
owns = "test code"
"""


def _old_rule(
    _root: Path, files: Iterable[str], _roots: Iterable[str] = ()
) -> PythonPackages:
    """Package detection before graph rule 1: nothing under ``scripts/``."""
    python = frozenset(path for path in files if path.endswith(".py"))
    return PythonPackages(packages=(), files=python, held={}, notes=())


def _setup(
    git_repo: Callable[[dict[str, str]], Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    root = git_repo({**FILES, "agent-practice-sprawl.toml": AGENT_PRACTICE_SPRAWL_TOML})
    edges = tmp_path / "grimp.json"
    edges.write_text(
        json.dumps(
            {"edges": [[f"{PKG}/x.py", f"{PKG}/y.py"], [f"{PKG}/x.py", f"{PKG}/z.py"]]}
        ),
        encoding="utf-8",
    )
    grimp = tmp_path / "grimp.py"
    grimp.write_text(
        f"import sys\nsys.stdout.write(open({str(edges)!r}).read())\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_GRIMP", f"{sys.executable} {grimp}")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", "true")
    report = tmp_path / "jscpd.json"
    report.write_text('{"duplicates": []}', encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", f"{sys.executable} {FAKE_TOOL}")
    monkeypatch.setenv("FAKE_TOOL_REPORT", str(report))
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", "true")
    return root


def _check(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, list[str]]:
    code = main(["check", "--update", "--root", str(root)])
    lines = capsys.readouterr().out.splitlines()
    return code, lines


def _commit(root: Path) -> None:
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(
        ["git", "commit", "-qm", "baseline"], cwd=root, check=True, capture_output=True
    )


def _old_baseline(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Write and commit a baseline as the old rule saw the repo, with no version."""
    with monkeypatch.context() as patch:
        patch.setattr(code_sources, "python_packages", _old_rule)
        _check(root, capsys)
    path = root / BASELINE_PATH
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["sections"]["edges"] == {}
    del data["graph_rule"]
    path.write_text(json.dumps(data), encoding="utf-8")
    _commit(root)


def test_old_baseline_upgrades_with_one_warn_then_check_is_quiet(
    git_repo: Callable[[dict[str, str]], Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _setup(git_repo, tmp_path, monkeypatch)
    _old_baseline(root, monkeypatch, capsys)
    assert load_baseline(root).graph_rule == 0

    code, lines = _check(root, capsys)
    assert code == 0
    assert not [line for line in lines if line.startswith("FAIL")]
    warns = [line for line in lines if line.startswith("WARN")]
    assert len(warns) == 1
    assert warns[0].startswith(
        "WARN baseline graph: Python package detection changed (graph rule 0 -> 1); "
        "re-seeded edges"
    )
    upgraded = load_baseline(root)
    assert upgraded.graph_rule == GRAPH_RULE
    assert set(upgraded.sections["edges"]) == {
        f"x -> lib : {PKG}/y.py",
        f"x -> lib : {PKG}/z.py",
    }

    _commit(root)
    code, lines = _check(root, capsys)
    assert code == 0
    assert lines[-1] == "0 fail, 0 warn (enforce)"


def test_same_baseline_with_current_rule_would_fail(
    git_repo: Callable[[dict[str, str]], Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Without the upgrade step, each newly visible import is a FAIL."""
    root = _setup(git_repo, tmp_path, monkeypatch)
    _old_baseline(root, monkeypatch, capsys)
    path = root / BASELINE_PATH
    data = json.loads(path.read_text(encoding="utf-8"))
    data["graph_rule"] = GRAPH_RULE
    path.write_text(json.dumps(data), encoding="utf-8")
    _commit(root)
    code, lines = _check(root, capsys)
    assert code == 1
    assert len([line for line in lines if line.startswith("FAIL edges")]) == 2
