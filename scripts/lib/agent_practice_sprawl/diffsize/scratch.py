"""Where a check may write scratch files, and cleaning up when it is stopped."""

from __future__ import annotations

import os
import signal
import tempfile
import threading
import tomllib
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Generator
    from types import FrameType


def writable_dir(path: Path) -> bool:
    return path.is_dir() and os.access(path, os.W_OK | os.X_OK)


def scratch_candidates() -> tuple[Path, ...]:
    """Return ``[disk_scratch]`` ``path``, then ``fallback_paths``, from the host's host.toml."""
    try:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        text = (base / "agent-practice" / "host.toml").read_text(encoding="utf-8")
        table: dict[str, object] = tomllib.loads(text).get("disk_scratch", {})
        fallbacks = table.get("fallback_paths", [])
    except (AttributeError, OSError, RuntimeError, ValueError):
        return ()
    extra = cast("list[object]", fallbacks) if isinstance(fallbacks, list) else []
    paths = [table.get("path"), *extra]
    return tuple(Path(p) for p in paths if isinstance(p, str) and p)


def scratch_dir() -> Path:
    """Return a writable directory for large temporary Git objects, off /tmp when possible."""
    candidates: list[Path] = []
    if (env_tmp := os.environ.get("TMPDIR")) and os.path.normpath(env_tmp) != "/tmp":
        candidates.append(Path(env_tmp))
    candidates.extend(scratch_candidates())
    for candidate in candidates:
        if writable_dir(candidate):
            return candidate
    return Path(tempfile.gettempdir())


def _terminate(signum: int, _frame: FrameType | None) -> None:
    raise SystemExit(128 + signum)


@contextmanager
def unwind_on_sigterm() -> Generator[None]:
    """Let a terminated or interrupted CLI unwind its temporary directories."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = [
        (signum, signal.getsignal(signum)) for signum in (signal.SIGTERM, signal.SIGINT)
    ]
    changed = [
        (signum, handler)
        for signum, handler in previous
        if handler in (signal.SIG_DFL, signal.default_int_handler)
    ]
    for signum, _handler in changed:
        signal.signal(signum, _terminate)
    try:
        yield
    finally:
        for signum, handler in changed:
            signal.signal(signum, handler)
