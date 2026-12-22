"""The ``agent-practice-sprawl test-select`` report. Git stays in the command line."""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches
from agent_practice_sprawl.lines import TESTS_MODULE, UNASSIGNED, module_of
from agent_practice_sprawl.testselect.select import is_pytest_file, select

if TYPE_CHECKING:
    import argparse
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config, Module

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
        if is_pytest_file(path):
            found.add("./" + path)
    if not matched:
        return set(), f"no file matches {glob}"
    return found, ""


def _importers(
    root: Path, cfg: Config, paths: Sequence[str], inventory: Sequence[str]
) -> set[str]:
    """Pytest files that import a changed non-source Python file, at any depth."""
    others = [
        path
        for path in inventory
        if path.endswith(".py") and module_of(cfg, path) in (UNASSIGNED, TESTS_MODULE)
    ]
    queue = [path for path in paths if path in others]
    seen = set(queue)
    texts = {
        path: (root / path).read_text(encoding="utf-8", errors="replace")
        for path in others
        if queue and (root / path).is_file()
    }
    while queue:
        stem = re.escape(PurePosixPath(queue.pop()).stem)
        use = re.compile(
            rf"^\s*(?:from\s+(?:[\w.]*\.)?{stem}\s+import|(?:from\s+\S+\s+)?import\s[^#\n]*\b{stem}\b)",
            re.MULTILINE,
        )
        found = [p for p, text in texts.items() if p not in seen and use.search(text)]
        seen.update(found)
        queue.extend(found)
    return {"./" + path for path in seen if is_pytest_file(path)}


def _module_files(
    root: Path, module: Module, inventory: Sequence[str]
) -> tuple[set[str], str]:
    """Return one module's pytest files, or a full-suite reason."""
    found: set[str] = set()
    for glob in module.tests:
        files, reason = _pytest_glob(root, glob, inventory)
        if reason:
            return set(), reason
        found.update(files)
    return found, "" if found else f"no pytest files for {module.name}"


def pytest_files(
    root: Path, cfg: Config, paths: Sequence[str], inventory: Sequence[str]
) -> tuple[list[str], str]:
    """Return safe pytest arguments, or no arguments and a full-suite reason.

    ``["none"]`` means the change needs no tests; it is not a pytest path.
    """
    if any(path.strip() != path or "\\" in path or "\ufffd" in path for path in paths):
        return [], "ambiguous changed path"
    if any((root / path).name in SHARED for path in paths):
        return [], "shared test or build configuration changed"
    choice = select(cfg, paths)
    if choice.mode == "full" or not choice.tests:
        nothing = choice.mode == "selected" and any(paths)
        return ([NOTHING], "") if nothing else ([], choice.reason or "empty change set")
    selected = _importers(root, cfg, paths, inventory)
    for module in cfg.modules:
        if module.name not in choice.modules:
            continue
        found, reason = _module_files(root, module, inventory)
        if reason:
            return [], reason
        selected.update(found)
    return sorted(selected), ""
