"""The ``agent-practice-sprawl sh-scan`` command: print a shell scan as text or JSON."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.shscan.scan import scan_shell, shell_files

if TYPE_CHECKING:
    import argparse
    from collections.abc import Mapping

    from agent_practice_sprawl.shscan.tree import ShFile

SH_SCAN_HELP: Final = "list each shell script's sources, functions and calls"
EXIT_OK: Final = 0
EXIT_UNAVAILABLE: Final = 2


def render_text(scan: Mapping[str, ShFile]) -> str:
    """One line per source, unresolved source, function and call."""
    lines: list[str] = []
    for path, file in scan.items():
        if file.error:
            lines.append(f"{path}: warning: shfmt cannot parse it: {file.error}")
        lines += [f"{path} source {target}" for target in file.sources]
        lines += [
            f"{path}:{line}: warning: unresolved source {text}"
            for line, text in file.unresolved
        ]
        lines += [
            f"{path} function {f.name} bytes {f.start}-{f.end}" for f in file.functions
        ]
        lines += [f"{path}:{line} call {name}" for name, line in file.calls]
    return "".join(f"{line}\n" for line in lines)


def render_json(scan: Mapping[str, ShFile]) -> str:
    """The scan as one JSON object keyed by path."""
    out = {path: asdict(file) for path, file in scan.items()}
    for item in out.values():
        del item["path"]
    return json.dumps(out, indent=2) + "\n"


def sh_scan_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the options of ``agent-practice-sprawl sh-scan`` to its subcommand parser."""
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument(
        "paths", nargs="*", help="repo-relative scripts (default: every shell file)"
    )


def sh_scan(args: argparse.Namespace) -> int:
    """Print the scan; exit 2 with a ``tool-unavailable`` warning when shfmt fails."""
    given: Path | None = args.root
    root = Path.cwd() if given is None else given
    paths: list[str] = args.paths
    as_json: bool = args.json
    scan = scan_shell(root, paths or shell_files(root))
    if isinstance(scan, ToolResult):
        sys.stderr.write(
            f"agent-practice-sprawl: warning: tool-unavailable sh-scan: {scan.error}\n"
        )
        return EXIT_UNAVAILABLE
    sys.stdout.write(render_json(scan) if as_json else render_text(scan))
    return EXIT_OK
