"""The ``agent-practice-sprawl test-select`` report. Git stays in the command line."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches
from agent_practice_sprawl.testselect.select import select

if TYPE_CHECKING:
    import argparse
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config

HELP: Final = (
    "print test globs for changes since a commit, or full when a charter cannot select"
)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add ``--base`` and ``--format`` to a parser that already has ``--root``."""
    parser.add_argument("--base", required=True, help="git revision; compared with the working tree")  # fmt: skip
    parser.add_argument("--format", choices=("text", "json", "pytest"), default="text")
    parser.add_argument(
        "--record-selection",
        action="store_true",
        help="count this pytest selection in weekly local metrics",
    )


def render(cfg: Config, paths: Sequence[str], style: str) -> str:
    """Return the text or JSON report for ``paths``."""
    choice = select(cfg, paths)
    if style == "json":
        return json.dumps(asdict(choice)) + "\n"
    lines = [choice.mode]
    if choice.mode == "full":
        lines.append(choice.reason)
    else:
        lines.extend(choice.tests)
    return "\n".join(lines) + "\n"


def _pytest_glob(
    root: Path, glob: str, inventory: Sequence[str]
) -> tuple[set[str], str]:
    """Validate every match, including fixtures, before returning pytest paths."""
    found: set[str] = set()
    matched = False
    for path in inventory:
        if not matches(path, (glob,)):
            continue
        file = root / path
        if (
            not file.is_file()
            or file.resolve() != file.absolute()
            or not path.isprintable()
            or "::" in path
            or "\ufffd" in path
        ):
            return set(), f"unsafe or missing test under {glob}"
        matched = True
        if "fixtures" not in file.relative_to(root).parts and (
            file.match("test_*.py") or file.match("*_test.py")
        ):
            found.add("./" + path)
    if not matched:
        return set(), f"no file matches {glob}"
    return found, ""


def pytest_files(
    root: Path, cfg: Config, paths: Sequence[str], inventory: Sequence[str]
) -> tuple[list[str], str]:
    """Return safe pytest arguments, or no arguments and a full-suite reason."""
    if any(path.strip() != path or "\\" in path or "\ufffd" in path for path in paths):
        return [], "ambiguous changed path"
    if any(
        (root / path).name
        in {
            "conftest.py",
            "pytest.ini",
            "pyproject.toml",
            "tox.ini",
            "setup.cfg",
            "justfile",
            "uv.lock",
        }
        for path in paths
    ):
        return [], "shared test or build configuration changed"
    choice = select(cfg, paths)
    if choice.mode == "full" or not choice.tests:
        return [], choice.reason or "empty change set"
    selected: set[str] = set()
    for module in cfg.modules:
        if module.name not in choice.modules:
            continue
        found: set[str] = set()
        for glob in module.tests:
            files, reason = _pytest_glob(root, glob, inventory)
            if reason:
                return [], reason
            found.update(files)
        if not found:
            return [], f"no pytest files for {module.name}"
        selected.update(found)
    return sorted(selected), ""
