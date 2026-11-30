"""Preview basic Markdown cleanup candidates on the working tree."""

from __future__ import annotations

import hashlib
import shlex
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

from agentic_sprawl.files import listed_files

if TYPE_CHECKING:
    from argparse import Namespace


def _markdown_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in listed_files(root):
        file = root / path
        if file.suffix.lower() == ".md" and file.resolve() == file:
            files.append(file)
    return files


def _findings(root: Path, files: list[Path]) -> list[str]:
    empty: list[str] = []
    by_digest: defaultdict[str, list[str]] = defaultdict(list)
    for file in files:
        path = repr(file.relative_to(root).as_posix())
        if file.stat().st_size == 0:
            empty.append(f"empty: {path}")
        else:
            with file.open("rb") as contents:
                digest = hashlib.file_digest(contents, "sha256").hexdigest()
            by_digest[digest].append(path)
    duplicates = [
        "identical bytes: " + ", ".join(group)
        for group in sorted(by_digest.values())
        if len(group) > 1
    ]
    return empty + duplicates


def _documentation_tool(root: Path) -> tuple[str, str | None]:
    for tool in ("agentic-docs", "docgraph"):
        if (root / f"{tool}.toml").is_file():
            if shutil.which(tool) is None:
                return tool, f"{tool}: configured but unavailable on PATH"
            return tool, None
    return "agentic-docs", "agentic-docs: no agentic-docs.toml or docgraph.toml"


def cli_main(args: Namespace) -> int:
    """List files, mechanical candidates and the optional documentation-tool handoff."""
    given: Path | None = args.root
    root = Path.cwd() if given is None else given.resolve()
    tool, problem = _documentation_tool(root)
    preview = [tool, "cleanup", "--repo", str(root), "--dry-run", "--json"]
    if args.agentic_docs:
        if problem is not None:
            sys.stderr.write(f"agentic-sprawl: error: {problem}\n")
            return 2
        status = subprocess.run(preview, check=False).returncode
        return status if status >= 0 else 128 - status

    files = _markdown_files(root)
    noun = "file" if len(files) == 1 else "files"
    lines = [f"{len(files)} Markdown {noun} (read-only preview)"]
    lines.extend(f"  {file.relative_to(root).as_posix()!r}" for file in files)
    lines.extend(_findings(root, files))
    lines.append(problem or f"{tool} preview: " + shlex.join(preview))
    sys.stdout.write("\n".join(lines) + "\n")
    return 0
