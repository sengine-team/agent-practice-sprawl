"""Find smells in shell scripts whose name has no suffix.

ast-grep picks a file's language from its name, so it skips a script such as
``bin/deploy``. This scans a copy of each under a ``.bash`` name, with the
smell rules only, and gives every match its real path back.
"""

from __future__ import annotations

import tempfile
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.readers.astgrep import run_astgrep
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.smells.catalogue import CATALOGUE_PATH

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.readers.matches import Match

SMELL_RULES: Final = CATALOGUE_PATH.parent / "ast-grep" / "sgconfig.yml"


def suffixless_smells(
    root: Path, scripts: Sequence[str], *, timeout: float
) -> list[Match] | ToolResult:
    """The ``smell-`` matches in ``scripts``, shell files without a suffix."""
    if not scripts:
        return []
    copies = {f"{index}.bash": path for index, path in enumerate(scripts)}
    with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-") as folder:
        for copy, path in copies.items():
            (Path(folder) / copy).write_bytes((root / path).read_bytes())
        found = run_astgrep(Path(folder), list(copies), SMELL_RULES, timeout=timeout)
    if isinstance(found, ToolResult):
        return found
    return [replace(match, path=copies[match.path]) for match in found]
