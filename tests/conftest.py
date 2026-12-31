"""Put the plugin's scripts directory on sys.path so tests import agent_practice_sprawl."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable

SCRIPTS = str(Path(__file__).parents[1] / "scripts" / "lib")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
FIXTURES = Path(__file__).parent / "fixtures"
# The fake uses only the standard library. Skip site initialization on every call.
FAKE_TOOL = f"{sys.executable} -S {FIXTURES / 'fake_tool.py'}"
QUIET_NOOP = shutil.which("true") or f"{sys.executable} -S -c pass"
QUIET_SMELL_TOOL = (
    f"{sys.executable} -S {FIXTURES / 'fake_smell_tool.py'} "
    f"{FIXTURES / 'empty-list.json'} {FIXTURES / 'empty-list.json'} 0"
)
QUIET_KNIP = (
    f"{sys.executable} -S {FIXTURES / 'fake_smell_tool.py'} "
    f"{FIXTURES / 'empty-knip.json'} {FIXTURES / 'empty-list.json'} 0"
)
SMELL_TOOLS = (
    "RUFF",
    "PYDOCLINT",
    "COMPLEXIPY",
    "ESLINT",
    "GRIFFE",
    "VULTURE",
    "DEPTRY",
    "MACHETE",
    "SEMVER_CHECKS",
)
QUIET_SYMBOLS_TOOL = QUIET_NOOP


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "slow: runs a real external tool, such as uv with grimp"
    )


@pytest.fixture(autouse=True)
def quiet_smell_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand in for ruff, pydoclint, complexipy, ESLint and the symbols tool with
    tools that find nothing.

    Every ``agent-practice-sprawl`` run measures smells, so without this each CLI test
    would start the real linters through uvx and npx. A test of a real tool
    removes its variable with ``monkeypatch.delenv``.
    """
    for name in SMELL_TOOLS:
        monkeypatch.setenv(f"AGENT_PRACTICE_SPRAWL_{name}", QUIET_SMELL_TOOL)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_KNIP", QUIET_KNIP)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", QUIET_NOOP)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_SYMBOLS", "tree-sitter")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_TREE_SITTER", QUIET_SYMBOLS_TOOL)


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def git_repo(tmp_path: Path) -> Callable[[dict[str, str]], Path]:
    """Return a factory that makes a committed git repo holding ``files``."""

    def make(files: dict[str, str]) -> Path:
        root = tmp_path / "repo"
        root.mkdir()
        _git(root, "init", "-q")
        with (root / ".git" / "config").open("a", encoding="utf-8") as fh:
            fh.write(
                "[user]\n\tname = Test\n\temail = test@example.invalid\n"
                "[commit]\n\tgpgsign = false\n"
            )
        for rel, text in files.items():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        if files:
            _git(root, "add", "-A")
        _git(root, "commit", "-q", "--allow-empty", "-m", "init")
        return root

    return make
