"""Run the check in its own process group, within the time budget."""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.commands import common
from agent_practice_sprawl.diffsize.scratch import (
    scratch_dir,
    unwind_on_sigterm,
)
from agent_practice_sprawl.names import APP, APPROVAL_CONTEXT_ENV, APPROVAL_ROOT_ENV
from agent_practice_sprawl.root import SHIM

if TYPE_CHECKING:
    from collections.abc import Sequence
TIME_CAP: Final = 30.0
TIMEOUT_ENV: Final = "AGENT_PRACTICE_SPRAWL_HOOK_TIMEOUT"
SUMMARY_TIMEOUT: Final = 5.0
REAP_TIMEOUT: Final = 2.0
JUSTFILES: Final = ("justfile", "Justfile", ".justfile")


def hook_timeout() -> float:
    """Return the time cap, which ``AGENT_PRACTICE_SPRAWL_HOOK_TIMEOUT`` can only lower."""
    try:
        wanted = float(os.getenv(TIMEOUT_ENV, ""))
    except ValueError:
        return TIME_CAP
    return min(TIME_CAP, wanted) if wanted > 0 else TIME_CAP


def _recipe(root: Path) -> str | None:
    """The repo's local recipe when its justfile defines one for Agent Practice Sprawl."""
    just = shutil.which("just")
    if just is None or not any((root / name).is_file() for name in JUSTFILES):
        return None
    try:
        done = subprocess.run(
            [just, "--summary"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=SUMMARY_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return APP if done.returncode == 0 and APP in done.stdout.split() else None


def windows_check(argv: list[str]) -> list[str]:
    """On Windows, run the checkout shim through this Python, not through bash."""
    if os.name != "nt" or not argv:
        return argv
    shim = Path(argv[0])
    main = shim.resolve().parent / "agent_practice_sprawl_main.py"
    if shim.name != "agent-practice-sprawl" or not main.is_file():
        return argv
    return [sys.executable, "-I", str(main), *argv[1:]]


def _command(root: Path) -> tuple[list[str], str]:
    """Return the check argv and the runner name recorded in the report."""
    if (name := _recipe(root)) is not None:
        return ["just", name, "--format", "json"], f"just {name}"
    return [str(SHIM), "check", "--format", "json", "--root", str(root)], str(SHIM)  # fmt: skip


def command_for(root: Path, state_root: Path) -> tuple[list[str], str, Path]:
    if state_root.resolve() == root.resolve():
        argv, runner = _command(root)
        return argv, runner, root
    if (name := _recipe(state_root)) is not None:
        argv = ["just", name, "--format", "json", "--root", str(root), "--sidecar", str(state_root)]  # fmt: skip
        return argv, f"just {name}", state_root
    argv = [str(SHIM), "check", "--format", "json", "--root", str(root), "--sidecar", str(state_root)]  # fmt: skip
    return argv, str(SHIM), root


@dataclass(frozen=True)
class CheckRun:
    returncode: int
    stdout: str
    stderr: str


def _stop_group(proc: subprocess.Popen[str]) -> None:
    """Stop ``proc`` and the processes it started. A process that already exited is fine."""
    if os.name == "nt":
        # start_new_session maps to a new process group. taskkill /T stops that tree.
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)


def run_check(
    argv: Sequence[str],
    cwd: Path,
    timeout: float,
    *,
    approval_root: Path | None = None,
    state_root: Path | None = None,
) -> CheckRun | None:
    """Run ``argv`` in its own process group; on timeout kill the group, return None.

    Raises ``OSError`` when the command cannot start.
    """
    env = os.environ.copy()
    if APPROVAL_ROOT_ENV in env:
        env[APPROVAL_CONTEXT_ENV] = common.approval_context_for(
            approval_root or cwd, state_root
        )
        if scope := env[APPROVAL_ROOT_ENV]:
            env[APPROVAL_ROOT_ENV] = str(Path(scope).absolute())
    # The hook survives a group kill and can remove the check's scratch files.
    with unwind_on_sigterm(), tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-check-", dir=scratch_dir()) as scratch:  # fmt: skip
        env["TMPDIR"] = scratch
        proc = subprocess.Popen(
            list(argv), cwd=cwd, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True,
        )  # fmt: skip
        try:
            out, err = proc.communicate(timeout=timeout)
        except BaseException as error:
            # Kill the whole group: just and the tools it starts would outlive the wait.
            _stop_group(proc)
            # Wait for the child without reading pipes an escaped process may hold.
            with contextlib.suppress(subprocess.TimeoutExpired):
                _ = proc.wait(timeout=REAP_TIMEOUT)
            if isinstance(error, subprocess.TimeoutExpired):
                return None
            raise
        return CheckRun(proc.returncode, out, err)
