"""The ``agent-practice-sprawl test-select`` report. Git stays in the command line."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, replace
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches
from agent_practice_sprawl.lines import (
    TESTS_MODULE,
    UNASSIGNED,
    module_of,
    module_of_test,
)
from agent_practice_sprawl.testselect.select import select

if TYPE_CHECKING:
    import argparse
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config, Module
    from agent_practice_sprawl.testselect.select import Selection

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
        choice = _widen(cfg, choice, _importers(root, cfg, paths, inventory))
    if style == "json":
        return json.dumps(asdict(choice)) + "\n"
    lines = [choice.mode]
    if choice.mode == "full":
        lines.append(choice.reason)
    else:
        lines.extend(choice.tests)
    return "\n".join(lines) + "\n"


def _is_pytest_file(path: str) -> bool:
    file = PurePosixPath(path)
    named = file.match("test_*.py") or file.match("*_test.py")
    return named and "fixtures" not in file.parts


def _widen(cfg: Config, choice: Selection, importers: set[str]) -> Selection:
    """Add each importing test file, and its module, that ``choice`` does not show.

    The import search only adds. It reads plain ``import`` statements, so it
    is never a reason to leave a module or its consumers out.
    """
    extra = [p for p in sorted(importers) if not matches(p, choice.tests)]
    modules = dict.fromkeys(choice.modules)
    for path in extra:
        name = module_of_test(cfg, path)
        if name is not None and name != TESTS_MODULE:
            modules[name] = None
    return replace(choice, tests=(*choice.tests, *extra), modules=tuple(modules))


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
        if _is_pytest_file(path):
            found.add("./" + path)
    if not matched:
        return set(), f"no file matches {glob}"
    return found, ""


def _importers(
    root: Path, cfg: Config, paths: Sequence[str], inventory: Sequence[str]
) -> set[str]:
    """Pytest files that import a changed non-source Python file, at any depth."""

    def outside_source(path: str) -> bool:
        owner = module_of(cfg, path)
        return path.endswith(".py") and owner in (UNASSIGNED, TESTS_MODULE)

    others = [path for path in inventory if outside_source(path)]
    queue = [path for path in paths if outside_source(path)]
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
    return {path for path in seen if path in texts and _is_pytest_file(path)}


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
    importers = _importers(root, cfg, paths, inventory)
    if choice.mode == "full" or not (choice.tests or importers):
        nothing = choice.mode == "selected" and any(paths)
        return ([NOTHING], "") if nothing else ([], choice.reason or "empty change set")
    selected = {"./" + path for path in importers}
    for module in cfg.modules:
        if module.name not in choice.modules:
            continue
        found, reason = _module_files(root, module, inventory)
        if reason:
            return [], reason
        selected.update(found)
    return sorted(selected), ""
