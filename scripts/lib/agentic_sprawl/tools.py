"""Run an external tool and report failure as data, never as an exception."""

from __future__ import annotations

import shlex
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agentic_sprawl.renamed import env

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Generator, Sequence

MAX_ERROR_CHARS: Final = 200
NOISE_PREFIXES: Final = ("npm notice", "npm warn")


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    stdout: str
    error: str
    returncode: int = 0
    stderr: str = ""
    """A successful run's stderr, kept apart from stdout unless merged."""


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


def time_left(timeout: float) -> float:
    """Return ``timeout`` capped by this thread's deadline. Zero or less means none left."""
    at = _DEADLINE.at
    if at is None:
        return timeout
    return min(timeout, at - time.monotonic())


def _one_line(text: str) -> str:
    """Collapse text to its first non-empty line, capped in length."""
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:MAX_ERROR_CHARS]
    return ""


def _error_line(stderr: str) -> str:
    """Return the last non-empty stderr line that is not npm noise."""
    for line in reversed(stderr.splitlines()):
        stripped = line.strip()
        if stripped and not stripped.startswith(NOISE_PREFIXES):
            return stripped[:MAX_ERROR_CHARS]
    return ""


def failed(error: str) -> ToolResult:
    """Return a failed result that carries ``error`` unchanged."""
    return ToolResult(ok=False, stdout="", error=error)


def _failure(message: str) -> ToolResult:
    return failed(_one_line(message))


def _failed_tool(
    message: str,
    *,
    stdout: str,
    stderr: str | None,
    returncode: int,
    keep_output: bool,
) -> ToolResult:
    """A non-ok exit. ``keep_output`` keeps the full stdout and stderr."""
    if not keep_output:
        return _failure(message)
    return ToolResult(
        ok=False,
        stdout=stdout,
        error=_one_line(message),
        returncode=returncode,
        stderr=stderr or "",
    )


def parse_text[T](
    text: str,
    parse: Callable[[str], T],
    unparseable: str,
    errors: tuple[type[Exception], ...] = (ValueError,),
) -> T | ToolResult:
    """Return ``parse(text)``, or ``failed(unparseable)`` when it raises one of ``errors``."""
    try:
        return parse(text)
    except errors:
        return failed(unparseable)


def parse_output[T](
    result: ToolResult,
    parse: Callable[[str], T],
    unparseable: str,
    errors: tuple[type[Exception], ...] = (ValueError,),
) -> T | ToolResult:
    """Return a failed ``result`` as it is, else ``parse_text`` of its stdout."""
    if not result.ok:
        return result
    return parse_text(result.stdout, parse, unparseable, errors)


def _windows_npx() -> list[str] | None:
    """Find the npx entry point bundled beside a native Windows Node.js."""
    if (node := shutil.which("node.exe")) is None:
        return None
    script = Path(node).parent / "node_modules" / "npm" / "bin" / "npx-cli.js"
    return [node, str(script)] if script.is_file() else None


def _launcher(env_var: str, default: tuple[str, ...]) -> Sequence[str] | ToolResult:
    try:
        override = shlex.split(env(env_var))
    except ValueError:
        return _failure(f"{env_var}: invalid command line")
    if override:
        return override
    if sys.platform != "win32" or default[0] != "npx":
        return default
    npx = _windows_npx()
    if npx is None:
        return _failure("npx: install Node.js with npm beside node.exe")
    # Keep repository paths out of cmd.exe's batch argument parser.
    return [*npx, *default[1:]]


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

    The command is ``shlex.split(env(env_var))`` when that variable is
    set and non-empty, otherwise ``default``. A missing executable, a timeout
    or an exit code outside ``ok_codes`` gives ``ok=False``. The timeout is
    capped by the thread's ``tool_deadline``. A linter that exits 1 when it
    finds something passes ``ok_codes=(0, 1)``. A tool that prints its report
    on stderr passes ``stderr_to_stdout=True``, which merges the two streams; then
    an error line comes from the merged output. With the default, an error line
    comes from stderr, or from stdout when stderr is empty. ``ToolResult.returncode`` is the exit code. ``stdin``,
    when given, is the text the tool reads on its standard input. With
    ``keep_output``, a failed run still carries the full stdout and stderr;
    the error line is unchanged.
    """
    launcher = _launcher(env_var, default)
    if isinstance(launcher, ToolResult):
        return launcher
    command = [*launcher, *args]
    limit = time_left(timeout)
    if limit <= 0:
        return _failure(f"{command[0]}: timeout, no time left in the source's slice")
    try:
        done = subprocess.run(
            command,
            cwd=cwd,
            input=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if stderr_to_stdout else subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=limit,
            check=False,
        )
    except FileNotFoundError:
        return _failure(f"{command[0]}: not found")
    except subprocess.TimeoutExpired:
        return _failure(f"{command[0]}: timeout after {limit:g}s")
    except OSError as exc:
        return _failure(f"{command[0]}: could not run ({exc.strerror or exc})")
    if done.returncode not in ok_codes:
        detail = _error_line(
            done.stdout if stderr_to_stdout else (done.stderr or done.stdout)
        )
        suffix = f": {detail}" if detail else ""
        message = f"{command[0]}: exit {done.returncode}{suffix}"
        return _failed_tool(
            message,
            stdout=done.stdout,
            stderr=done.stderr,
            returncode=done.returncode,
            keep_output=keep_output,
        )
    return ToolResult(
        ok=True,
        stdout=done.stdout,
        error="",
        returncode=done.returncode,
        stderr=done.stderr or "",
    )
