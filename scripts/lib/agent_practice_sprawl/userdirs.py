"""Folders the environment names: the user's XDG folders and the entries of ``PATH``."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

STATE_HOME_ENV: Final = "XDG_STATE_HOME"


def xdg_folder(variable: str, fallback: str) -> Path:
    """``$variable`` when it is an absolute path, else ``~/<fallback>``, per the XDG spec."""
    named = Path(os.environ.get(variable, ""))
    return named if named.is_absolute() else Path.home() / fallback


def state_home() -> Path:
    """``$XDG_STATE_HOME``, defaulting to ``~/.local/state``."""
    return xdg_folder(STATE_HOME_ENV, ".local/state")


def path_entries() -> list[str]:
    """The folders on ``PATH``, in order, without the empty ones."""
    return [name for name in os.environ.get("PATH", "").split(os.pathsep) if name]
