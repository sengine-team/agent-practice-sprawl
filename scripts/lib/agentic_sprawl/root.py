"""Find the agentic-sprawl tool root from this file's location.

A checkout keeps ``rules/`` and ``scripts/agentic-sprawl`` at the repository root.
An installed wheel ships ``rules/`` and ``tools/`` inside the ``agentic-sprawl``
package, so the same walk finds them there. Callers keep using ``TOOL_ROOT``
and ``SHIM``; both are resolved once, at import.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Final

_MARKER: Final = Path("rules") / "licenses.toml"


def tool_root() -> Path:
    """Return the directory that holds ``rules/licenses.toml``."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / _MARKER).is_file():
            return parent
    message = (
        "agentic-sprawl tool root not found: no rules/licenses.toml above this file"
    )
    raise RuntimeError(message)


def command_path() -> Path:
    """Return the ``agentic-sprawl`` command for messages and the Stop hook.

    A checkout and a built plugin have ``scripts/agentic-sprawl`` beside ``rules/``.
    An installed wheel does not. Use the running console script when that
    file exists, then ``agentic-sprawl`` on ``PATH``, then the bare name ``agentic-sprawl``.
    """
    return resolve_command(
        tool_root(), Path(sys.argv[0]), shutil.which("agentic-sprawl")
    )


def resolve_command(root: Path, argv0: Path, on_path: str | None) -> Path:
    """Pick the command from a tool root, ``argv0`` and a ``PATH`` hit.

    Never return ``<root>/scripts/agentic-sprawl`` when that file is absent. A
    relative ``argv0`` is resolved only when the resolved file exists.
    """
    shim = root / "scripts" / "agentic-sprawl"
    if shim.is_file():
        return shim
    if argv0.name == "agentic-sprawl":
        resolved = argv0.resolve()
        if resolved.is_file():
            return resolved
    if on_path is not None:
        return Path(on_path)
    return Path("agentic-sprawl")


TOOL_ROOT: Final = tool_root()
SHIM: Final = command_path()
