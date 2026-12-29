"""Python import edges, read with grimp."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches, tracked_files
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.readers.graph import (
    GRAPH_TIMEOUT,
    FileEdge,
    OutputError,
    keep,
)
from agent_practice_sprawl.readers.package_coverage import (
    PythonPackages,
    python_packages,
)
from agent_practice_sprawl.readers.tool_result import ToolResult, parse_output
from agent_practice_sprawl.readers.tools import run_tool
from agent_practice_sprawl.root import TOOL_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from agent_practice_sprawl.config import Config

GRIMP_DUMP: Final = TOOL_ROOT / "tools" / "grimp_dump.py"
GRIMP_ENV: Final = "AGENT_PRACTICE_SPRAWL_GRIMP"
GRIMP_DEFAULT: Final = (
    "uv",
    "run",
    "--no-project",
    "--with",
    "grimp==3.20",
    "python",
    str(GRIMP_DUMP),
)
GRIMP_UNPARSEABLE: Final = "grimp: unparseable output"


def graph_python_files(files: Iterable[str], cfg: Config) -> list[str]:
    """Return the ``.py`` files the graph reads: generated and vendored ones left out."""
    return [
        path
        for path in files
        if path.endswith(".py")
        and not matches(path, cfg.generated)
        and not matches(path, cfg.vendor)
    ]


def parse_grimp_edges(text: str) -> list[FileEdge]:
    """Map grimp_dump.py's JSON to edges. Raises ``ValueError`` on bad shape."""
    data: object = json.loads(text)
    if not is_object(data):
        raise OutputError("output is not an object")
    raw = data.get("edges")
    if not is_list(raw):
        raise OutputError("output has no edges list")
    edges: list[FileEdge] = []
    for pair in raw:
        if not is_list(pair) or len(pair) != 2:
            raise OutputError("edge is not a pair")
        importer, imported = pair
        if not isinstance(importer, str) or not isinstance(imported, str):
            raise OutputError("edge path is not a string")
        edges.append(FileEdge(importer=importer, imported=imported))
    return edges


def python_file_edges(
    root: Path,
    cfg: Config,
    include_tests: bool = False,
    *,
    found: PythonPackages | None = None,
) -> list[FileEdge] | ToolResult:
    """Return import edges between tracked Python files, read from grimp.

    Only edges whose two files are among the packages' ``files`` count. By
    default those are the measured source files, minus generated and vendored
    ones, and with ``include_tests`` the test files as well. A caller that
    already ran ``python_packages`` passes its result as ``found``. grimp_dump.py
    puts every import root on ``sys.path`` at once, so an import from one
    root's package into another's becomes an edge. With no Python packages,
    returns ``[]`` without running grimp.
    """
    if found is None:
        listed = set(tracked_files(root, cfg))
        if include_tests:
            listed |= set(tracked_files(root, cfg, include_tests=True))
        found = python_packages(root, graph_python_files(listed, cfg), cfg.python_roots)
    if not found.packages:
        return []
    args: list[str] = []
    for source_root, name in found.packages:
        args += ["--package", source_root, name]
    timeout = cfg.graph_timeout_seconds or GRAPH_TIMEOUT
    result = run_tool(GRIMP_ENV, GRIMP_DEFAULT, args, root, timeout)
    edges = parse_output(result, parse_grimp_edges, GRIMP_UNPARSEABLE)
    if isinstance(edges, ToolResult):
        return edges
    return keep(edges, set(found.files))
