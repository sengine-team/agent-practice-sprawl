"""A temporary git repo and toml snippets for planfit tests."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


class Repo:
    def __init__(self, root: Path) -> None:
        self.root: Path = root
        _ = self.git("init", "-q", "-b", "master")
        _ = self.git("config", "user.email", "t@example.invalid")
        _ = self.git("config", "user.name", "t")

    def git(self, *args: str) -> str:
        done = subprocess.run(
            ["git", *args], cwd=self.root, capture_output=True, text=True, check=True
        )
        return done.stdout.strip()

    def write(self, path: str, text: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        _ = target.write_text(text, encoding="utf-8")

    def commit(self, message: str = "c") -> str:
        _ = self.git("add", "-A")
        _ = self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")


def module(name: str, paths: str, tests: str = "") -> str:
    test_line = f"tests = [{tests}]\n" if tests else ""
    return (
        f'[[module]]\nname = "{name}"\npaths = [{paths}]\n{test_line}'
        f'budget_lines = 1000\nreason = "r"\n'
    )
