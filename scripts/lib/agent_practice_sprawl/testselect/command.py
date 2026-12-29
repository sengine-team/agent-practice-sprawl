"""The ``agent-practice-sprawl test-select`` report. Git stays in the command line."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.testselect.related_files import (
    importing_tests,
    module_files,
    widen,
)
from agent_practice_sprawl.testselect.select import select

if TYPE_CHECKING:
    import argparse
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config

NOTHING: Final = "none"
SHARED: Final = frozenset(
    [
        "conftest.py",
        "pytest.ini",
        "pyproject.toml",
        "tox.ini",
        "setup.cfg",
        "justfile",
        "uv.lock",
    ]
)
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


def render(
    cfg: Config,
    paths: Sequence[str],
    style: str,
    *,
    root: Path,
    inventory: Sequence[str],
) -> str:
    """Return the text or JSON report for ``paths``."""
    choice = select(cfg, paths)
    if choice.mode == "selected":
        choice = widen(cfg, choice, importing_tests(root, cfg, paths, inventory))
    if style == "json":
        return json.dumps(asdict(choice)) + "\n"
    lines = [choice.mode]
    if choice.mode == "full":
        lines.append(choice.reason)
    else:
        lines.extend(choice.tests)
    return "\n".join(lines) + "\n"


def _refusal(root: Path, paths: Sequence[str]) -> str:
    """Why these paths cannot be narrowed for pytest, or an empty string."""
    if any(path.strip() != path or "\\" in path or "\ufffd" in path for path in paths):
        return "ambiguous changed path"
    if any((root / path).name in SHARED for path in paths):
        return "shared test or build configuration changed"
    return ""


def pytest_files(
    root: Path, cfg: Config, paths: Sequence[str], inventory: Sequence[str]
) -> tuple[list[str], str]:
    """Return safe pytest arguments, or no arguments and a full-suite reason.

    ``["none"]`` means the change needs no tests; it is not a pytest path.
    """
    if refused := _refusal(root, paths):
        return [], refused
    choice = select(cfg, paths)
    importers = importing_tests(root, cfg, paths, inventory)
    if choice.mode == "full" or not (choice.tests or importers):
        nothing = choice.mode == "selected" and any(paths)
        return ([NOTHING], "") if nothing else ([], choice.reason or "empty change set")
    selected = {"./" + path for path in importers}
    for module in cfg.modules:
        if module.name not in choice.modules:
            continue
        found, reason = module_files(root, module, inventory)
        if reason:
            return [], reason
        selected.update(found)
    return sorted(selected), ""
