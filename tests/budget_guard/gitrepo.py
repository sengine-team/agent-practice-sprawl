"""Tiny real git repos with dated commits, for the raise-history tests."""

from __future__ import annotations

import os
import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

HEADER = '[growth]\nmode = "enforce"\nsource = ["**/*.py"]\ntests = ["tests/**"]\n'


def config(**budgets: int) -> str:
    """A agent-practice-sprawl.toml with one module per keyword, set to its budget."""
    tables = "".join(
        f'\n[[module]]\nname = "{name}"\npaths = ["{name}/**"]\n'
        f'tests = ["tests/**"]\nbudget_lines = {lines}\nreason = "r"\n'
        for name, lines in budgets.items()
    )
    return HEADER + tables


def git(
    root: Path, *args: str, day: str = "2026-01-01", committed: str | None = None
) -> str:
    env = {
        **os.environ,
        "GIT_COMMITTER_DATE": f"{committed or day}T12:00:00+00:00",
        "GIT_AUTHOR_DATE": f"{day}T12:00:00+00:00",
    }
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


def init(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q", "-b", "main")
    return root


def commit(
    root: Path, files: dict[str, str], day: str, *, committed: str | None = None
) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git(root, "add", "-A", day=day)
    git(root, "commit", "-q", "-m", "m", day=day, committed=committed)


def budgets(root: Path, *steps: tuple[int, str]) -> None:
    for lines, day in steps:
        commit(root, {"agent-practice-sprawl.toml": config(a=lines)}, day)
