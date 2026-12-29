"""Read import edges, Python and TypeScript, from a plain folder of one repo's files.

The folder is one repo's copy in the portfolio farm, read at ``HEAD``, so
there is no git listing: the files are found by walking the folder.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches
from agent_practice_sprawl.readers.depcruise_graph import ts_file_edges, ts_scan_args
from agent_practice_sprawl.readers.graph import FileEdge, imported_names
from agent_practice_sprawl.readers.grimp_graph import (
    graph_python_files,
    python_file_edges,
)
from agent_practice_sprawl.readers.package_coverage import python_packages
from agent_practice_sprawl.readers.tool_result import ToolResult

if TYPE_CHECKING:
    from collections.abc import Iterable

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.package_coverage import PythonPackages

SKIPPED_FOLDERS: Final = frozenset({".git", "node_modules", "__pycache__"})
TS_SUFFIXES: Final = (".ts", ".tsx")
PYTHON_ENDINGS: Final = (".py", "/__init__.py")


def folder_files(root: Path) -> list[str]:
    """List the files under ``root`` as sorted repo-relative POSIX paths."""
    found: list[str] = []
    for folder, names, files in os.walk(root):
        names[:] = [name for name in names if name not in SKIPPED_FOLDERS]
        base = Path(folder).relative_to(root)
        found.extend((base / name).as_posix() for name in files)
    return sorted(found)


def is_test_file(path: str, cfg: Config) -> bool:
    """True when ``path`` matches the repo's test globs."""
    return matches(path, cfg.tests)


def is_excluded(path: str, cfg: Config) -> bool:
    """True when ``path`` is generated or vendored."""
    return matches(path, cfg.generated) or matches(path, cfg.vendor)


def _read_files(root: Path, cfg: Config) -> list[str]:
    """The source and test files that the graph tools read."""
    return [
        path
        for path in folder_files(root)
        if (is_test_file(path, cfg) or matches(path, cfg.source))
        and not is_excluded(path, cfg)
    ]


def farm_scan_args(folder: str, tsconfig: str, files: list[str]) -> list[str]:
    """Build depcruise arguments that also reach tests beside ``src``.

    These are ``ts_scan_args``, plus, when ``<folder>/src`` is scanned, the
    first folder (or the file) under ``folder`` of each listed file outside
    ``src``, such as a ``tests`` folder beside it.
    """
    args = ts_scan_args(folder, tsconfig, files)
    src = PurePosixPath(folder, "src")
    outside = [
        PurePosixPath(p) for p in files if not PurePosixPath(p).is_relative_to(src)
    ]
    if len(outside) == len(files):
        return args
    steps = {PurePosixPath(folder, p.relative_to(folder).parts[0]) for p in outside}
    return [*args, *sorted(step.as_posix() for step in steps)]


def all_edges(root: Path, cfg: Config) -> list[FileEdge] | ToolResult:
    """Return import edges between source and test files, Python and TypeScript.

    Returns the tool's failure when grimp or dependency-cruiser fails.
    """
    files = _read_files(root, cfg)
    python = graph_python_files(files, cfg)
    found = python_packages(root, python, cfg.python_roots)
    py_edges = python_file_edges(root, cfg, include_tests=True, found=found)
    if isinstance(py_edges, ToolResult):
        return py_edges
    loose_tests = [p for p in python if is_test_file(p, cfg) and p not in found.held]
    py_edges = [*py_edges, *_ast_edges(root, found, loose_tests)]
    ts_files = {path for path in files if path.endswith(TS_SUFFIXES)}
    ts_edges = ts_file_edges(root, cfg, ts_files, farm_scan_args)
    if isinstance(ts_edges, ToolResult):
        return ts_edges
    return sorted({*py_edges, *ts_edges})


def _package_bases(name: str, found: PythonPackages) -> list[str]:
    """The path prefix of each package called ``name``, in package order."""
    return [
        "" if package.source_root == "." else f"{package.source_root}/"
        for package in found.packages
        if package.name == name
    ]


def _resolve(dotted: str, found: PythonPackages) -> str | None:
    """Return the held file an absolute dotted import names, longest match first."""
    parts = dotted.split(".")
    bases = _package_bases(parts[0], found)
    for count in range(len(parts), 0, -1):
        tail = "/".join(parts[:count])
        for path in (f"{b}{tail}{end}" for b in bases for end in PYTHON_ENDINGS):
            if path in found.held:
                return path
    return None


def _ast_edges(
    root: Path, found: PythonPackages, tests: Iterable[str]
) -> list[FileEdge]:
    """Read imports of test files grimp skips, such as a bare ``tests`` folder.

    Only absolute imports are read: a file outside every package has nothing
    to import relatively. A file that cannot be read or parsed has no edges.
    """
    edges: list[FileEdge] = []
    for test in tests:
        try:
            tree = ast.parse((root / test).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        for dotted in sorted(imported_names(tree)):
            target = _resolve(dotted, found)
            if target is not None:
                edges.append(FileEdge(test, target))
    return edges
