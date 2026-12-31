"""Run an external tool and report failure as data, never as an exception."""

from __future__ import annotations

import os
import subprocess
import threading
import time
from contextlib import contextmanager
from shutil import which
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.readers.launching import find_launcher, platform_argv
from agent_practice_sprawl.readers.tool_result import (
    MAX_ERROR_CHARS,
    ToolResult,
    failed_tool,
    failure,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Generator, Sequence
    from pathlib import Path
type Spec = tuple[str, tuple[str, ...]]
"""The environment variable that replaces a command, and the command."""
GATE_TIMEOUT: Final = 120.0
NOISE_PREFIXES: Final = ("npm notice", "npm warn")


class _Deadline(threading.local):
    """The current thread's deadline on the ``time.monotonic`` clock."""

    at: float | None = None


_DEADLINE: Final = _Deadline()


@contextmanager
def tool_deadline(at: float | None) -> Generator[None]:
    """Cap every tool call on this thread so it ends by ``at``.

    ``run_sources`` sets this in each worker thread, so a source that runs out
    of its time slice stops its tools rather than leaving them running.
    """
    previous = _DEADLINE.at
    _DEADLINE.at = at
    try:
        yield
    finally:
        _DEADLINE.at = previous


def current_deadline() -> float | None:
    """Return this thread's active deadline, if any."""
    return _DEADLINE.at


def time_left(timeout: float) -> float:
    """Return ``timeout`` capped by this thread's deadline. Zero or less means none left."""
    at = _DEADLINE.at
    if at is None:
        return timeout
    return min(timeout, at - time.monotonic())


def _error_line(stderr: str) -> str:
    for line in reversed(stderr.splitlines()):
        stripped = line.strip()
        if stripped and not stripped.startswith(NOISE_PREFIXES):
            return stripped[:MAX_ERROR_CHARS]
    return ""


def _decode(stream: bytes | str | None) -> str:
    raw = (
        stream.decode("utf-8", errors="replace")
        if isinstance(stream, bytes)
        else stream
    )
    return (raw or "").replace("\r\n", "\n")


def run_tool(
    env_var: str,
    default: tuple[str, ...],
    args: Sequence[str],
    cwd: Path,
    timeout: float,
    *,
    ok_codes: Collection[int] = (0,),
    stderr_to_stdout: bool = False,
    stdin: str | None = None,
    keep_output: bool = False,
) -> ToolResult:
    """Run a tool and return its output or a one-line error.

    Windows overrides keep backslashes and drop quotes; else ``default``.
    Missing executable, timeout, or exit outside ``ok_codes`` fails. Timeout is
    capped by the thread's ``tool_deadline``. A linter that exits 1 when it
    finds something passes ``ok_codes=(0, 1)``. A tool that prints its report
    on stderr passes ``stderr_to_stdout=True``, which merges the two streams; then
    an error line comes from the merged output. With the default, an error line
    comes from stderr, or from stdout when stderr is empty. ``ToolResult.returncode`` is the exit code. ``stdin``,
    when given, is the text the tool reads on its standard input. With
    ``keep_output``, a failed run still carries the full stdout and stderr;
    the error line is unchanged.
    """
    launcher = find_launcher(env_var, default)
    if isinstance(launcher, ToolResult):
        return launcher
    command = platform_argv([*launcher, *args])
    limit = time_left(timeout)
    if limit <= 0:
        return failure(f"{command[0]}: timeout, no time left in the source's slice")
    raw_stdin = stdin.encode("utf-8", errors="replace") if stdin is not None else None
    try:
        done = subprocess.run(
            command,
            cwd=cwd,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            input=raw_stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if stderr_to_stdout else subprocess.PIPE,
            timeout=limit,
            check=False,
        )
    except FileNotFoundError:
        return failure(f"{command[0]}: not found")
    except subprocess.TimeoutExpired:
        return failure(f"{command[0]}: timeout after {limit:g}s")
    except OSError as exc:
        return failure(f"{command[0]}: could not run ({exc.strerror or exc})")
    stdout, stderr = _decode(done.stdout), _decode(done.stderr)
    if done.returncode not in ok_codes:
        detail = _error_line(stdout if stderr_to_stdout else (stderr or stdout))
        suffix = f": {detail}" if detail else ""
        message = f"{command[0]}: exit {done.returncode}{suffix}"
        return failed_tool(
            message, stdout=stdout, stderr=stderr, returncode=done.returncode, keep_output=keep_output
        )  # fmt: skip
    return ToolResult(ok=True, stdout=stdout, error="", returncode=done.returncode, stderr=stderr)  # fmt: skip


def run_gate(
    spec: Spec,
    args: Sequence[str],
    root: Path,
    codes: Collection[int] = (0, 1),
    *,
    merge: bool = False,
) -> ToolResult:
    """Run a pinned tool that exits 1 when it finds something."""
    env, default = spec
    return run_tool(
        env, default, args, root, GATE_TIMEOUT, ok_codes=codes, stderr_to_stdout=merge
    )


def installed(spec: Spec, program: str) -> bool:
    return bool(os.getenv(spec[0], "")) or which(program) is not None
