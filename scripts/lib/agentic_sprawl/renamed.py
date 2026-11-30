"""Compatibility reads for names used before the Agentic Sprawl rename.

Every lookup here prefers the new name. It reads an old name only when the new
one is missing, and then says so once on stderr, naming the new name. When both
exist it uses the new one and says that too. Writes always go to the new name;
callers write to the new path themselves.
"""

from __future__ import annotations

import functools
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Collection

CONFIG: Final = "agentic-sprawl.toml"
SPRAWL_CONFIG: Final = "sprawl.toml"
FORMER_CONFIG: Final = "growth.toml"
STATE: Final = ".agentic-sprawl"
SPRAWL_STATE: Final = ".sprawl"
FORMER_STATE: Final = ".growth"
MARKER: Final = ".claude/agentic-sprawl-gate.local"
SPRAWL_MARKER: Final = ".claude/sprawl-gate.local"
FORMER_MARKER: Final = ".claude/growth-checks-gate.local"
APP: Final = "agentic-sprawl"
SPRAWL_APP: Final = "sprawl"
FORMER_APP: Final = "growth-checks"
RECIPE: Final = "agentic-sprawl"
SPRAWL_RECIPE: Final = "sprawl"
FORMER_RECIPE: Final = "growth"
ENV_PREFIX: Final = "AGENTIC_SPRAWL_"
FORMER_ENV_PREFIXES: Final = ("SPRAWL_", "GROWTH_CHECKS_", "GROWTH_CHECK_")


@functools.cache
def note(message: str) -> None:
    """Write ``agentic-sprawl: <message>`` to stderr, once per message per process.

    The cache is what makes it once; ``note.cache_clear()`` resets it.
    """
    sys.stderr.write(f"agentic-sprawl: {message}\n")


def choose(
    present: Collection[str], new: str, *former: str, where: str = ""
) -> str | None:
    """Pick ``new`` or ``former`` from the names that are ``present``.

    Returns ``new`` when it is present, ``former`` when only it is, else None.
    Notes the old name when it is read, and when both are present; ``where``
    starts the note, such as the repo the names are in.
    """
    old = next((name for name in former if name in present), None)
    if new in present:
        if old is not None:
            note(f"{where}both {new} and {old} exist; using {new}. Remove {old}.")
        return new
    if old is not None:
        note(f"{where}{old} is the old name; reading it. Rename it to {new}.")
    return old


def pick(new: Path, *former: Path) -> Path:
    """Read the first existing path in preference order."""
    present = {str(path) for path in (new, *former) if path.exists()}
    found = choose(present, str(new), *(str(path) for path in former))
    return Path(found) if found is not None else new


def config_file(root: Path) -> Path:
    """``root/agentic-sprawl.toml``, or ``root/growth.toml`` when only it exists."""
    return pick(root / CONFIG, root / SPRAWL_CONFIG, root / FORMER_CONFIG)


def state_folder(root: Path) -> Path:
    """``root/.agentic-sprawl``, or ``root/.growth`` when only it exists."""
    return pick(root / STATE, root / SPRAWL_STATE, root / FORMER_STATE)


def marker_file(root: Path) -> Path:
    """The Stop hook's opt-in marker, or the old one when only it exists."""
    return pick(root / MARKER, root / SPRAWL_MARKER, root / FORMER_MARKER)


def app_path(base: Path, *parts: str) -> Path:
    """``base/agentic-sprawl/<parts>``, or ``base/growth-checks/<parts>`` when only it exists.

    ``base`` is an XDG folder such as ``~/.local/state``; read from the result
    and write to ``base / APP`` instead.
    """
    return pick(
        base.joinpath(APP, *parts),
        base.joinpath(SPRAWL_APP, *parts),
        base.joinpath(FORMER_APP, *parts),
    )


def recipe(names: Collection[str]) -> str | None:
    """The justfile recipe that runs agentic-sprawl, from the recipe ``names``."""
    return choose(names, RECIPE, SPRAWL_RECIPE, FORMER_RECIPE)


def env(name: str) -> str:
    """``$name``, or the same variable under an old prefix when only it is set.

    ``AGENTIC_SPRAWL_RUFF`` falls back to ``GROWTH_CHECK_RUFF``, and ``AGENTIC_SPRAWL_HOOK_HOST``
    to ``GROWTH_CHECKS_HOOK_HOST``. When both are set the new one wins, with a
    note. Other names are read as they are.
    """
    value = os.environ.get(name, "")
    if not name.startswith(ENV_PREFIX):
        return value
    rest = name.removeprefix(ENV_PREFIX)
    olds = [p + rest for p in FORMER_ENV_PREFIXES if os.environ.get(p + rest)]
    if not olds:
        return value
    if value:
        note(f"both ${name} and ${olds[0]} are set; using ${name}.")
        return value
    note(f"${olds[0]} is the old name; reading it. Rename it to ${name}.")
    return os.environ[olds[0]]
