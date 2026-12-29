"""The hook's state folder, saved state and report log."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.names import APP

if TYPE_CHECKING:
    from collections.abc import Mapping
DIR_MODE: Final = 0o755
FILE_MODE: Final = 0o644
type Record = dict[str, object]


def json_line(data: Mapping[str, object]) -> str:
    return json.dumps(data, ensure_ascii=False)


def _xdg_state() -> Path:
    """Return ``$XDG_STATE_HOME``, defaulting to ``~/.local/state``."""
    xdg = os.environ.get("XDG_STATE_HOME", "")
    return (
        Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".local/state"
    )


def state_base() -> Path:
    """Return ``$XDG_STATE_HOME/agent-practice-sprawl``."""
    return _xdg_state() / APP


def state_dir(root: Path) -> Path:
    """Return ``<state base>/<repo-name>-<sha1(root)[:8]>`` for the repo at ``root``."""
    resolved = root.resolve()
    digest = hashlib.sha1(str(resolved).encode(), usedforsecurity=False).hexdigest()
    name = f"{resolved.name}-{digest[:8]}"
    return state_base() / name


@dataclass
class HookState:
    last_tree_hash: str | None = None
    blocks: dict[str, int] = field(default_factory=dict[str, int])
    last_pass_tree: str | None = None
    pending_pass_tree: str | None = None


def load_state(folder: Path) -> HookState:
    """Read ``state.json``. A missing or damaged file starts fresh state."""
    try:
        data: object = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return HookState()
    if not is_object(data):
        return HookState()
    last = data.get("last_tree_hash")
    raw_blocks = data.get("blocks")
    blocks = (
        {k: v for k, v in raw_blocks.items() if isinstance(v, int)}
        if is_object(raw_blocks)
        else {}
    )
    passed = data.get("last_pass_tree")
    pending = data.get("pending_pass_tree")
    return HookState(
        last if isinstance(last, str) else None,
        blocks,
        passed if isinstance(passed, str) else None,
        pending if isinstance(pending, str) else None,
    )


def make_dir(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(DIR_MODE)


def save_state(folder: Path, state: HookState) -> None:
    """Write ``state.json`` atomically at mode 0644."""
    make_dir(folder)
    text = json_line(asdict(state))
    fd, tmp = tempfile.mkstemp(prefix=".state-", suffix=".json", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        # mkstemp creates 0600; another uid must read this, so chmod before rename.
        Path(tmp).chmod(FILE_MODE)
        Path(tmp).replace(folder / "state.json")
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def append_report(folder: Path, record: Record) -> None:
    make_dir(folder)
    path = folder / "reports.jsonl"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, FILE_MODE)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        # Windows has no fchmod; the open flags are the mode it can honor.
        if hasattr(os, "fchmod"):
            os.fchmod(fh.fileno(), FILE_MODE)
        fh.write(json_line(record) + "\n")
