"""Run an external tool and report failure as data, never as an exception."""

from __future__ import annotations

import os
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
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:MAX_ERROR_CHARS]
    return ""


def _error_line(stderr: str) -> str:
    for line in reversed(stderr.splitlines()):
        stripped = line.strip()
        if stripped and not stripped.startswith(NOISE_PREFIXES):
            return stripped[:MAX_ERROR_CHARS]
    return ""


def failed(error: str) -> ToolResult:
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
    if not result.ok:
        return result
    return parse_text(result.stdout, parse, unparseable, errors)


def _windows_npx() -> list[str] | None:
    if (node := shutil.which("node.exe")) is None:
        return None
    script = Path(node).parent / "node_modules" / "npm" / "bin" / "npx-cli.js"
    return [node, str(script)] if script.is_file() else None


def _launcher(env_var: str, default: tuple[str, ...]) -> Sequence[str] | ToolResult:
    try:
        words = shlex.split(os.getenv(env_var, ""), posix=sys.platform != "win32")
        override = (
            [
                w[1:-1] if len(w) > 1 and w[0] == w[-1] and w[0] in "\"'" else w
                for w in words
            ]
            if sys.platform == "win32"
            else words
        )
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


def _shebang_interpreter(path: Path) -> list[str] | None:
    try:
        with path.open("rb") as handle:
            head = handle.readline(256)
    except OSError:
        head = b""
    decoded = head[2:].decode("utf-8", "replace").strip().split()
    words = decoded if head.startswith(b"#!") else []
    if words and Path(words[0]).name == "env":
        words = words[1:]
        while words and words[0].startswith("-"):
            words = words[1:]
    program = words[0] if words else ""
    if program and not Path(program).is_file():
        python = Path(program).name.startswith("python")
        program = sys.executable if python else shutil.which(Path(program).name) or ""
    return [program, *words[1:]] if program else None


def _script_file(program: str) -> Path | None:
    direct = Path(program)
    if direct.is_file() or program != direct.name:
        return direct if direct.is_file() else None
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if directory and (Path(directory) / program).is_file():
            return Path(directory) / program
    return None


def _windows_argv(command: Sequence[str]) -> list[str]:
    script = _script_file(command[0]) if command else None
    interpreter = None if script is None else _shebang_interpreter(script)
    if script is None or interpreter is None:
        return list(command)
    return [*interpreter, str(script), *command[1:]]


def platform_argv(command: Sequence[str]) -> list[str]:
    return _windows_argv(command) if sys.platform == "win32" else list(command)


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
    launcher = _launcher(env_var, default)
    if isinstance(launcher, ToolResult):
        return launcher
    command = platform_argv([*launcher, *args])
    limit = time_left(timeout)
    if limit <= 0:
        return _failure(f"{command[0]}: timeout, no time left in the source's slice")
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
        return _failure(f"{command[0]}: not found")
    except subprocess.TimeoutExpired:
        return _failure(f"{command[0]}: timeout after {limit:g}s")
    except OSError as exc:
        return _failure(f"{command[0]}: could not run ({exc.strerror or exc})")
    stdout, stderr = _decode(done.stdout), _decode(done.stderr)
    if done.returncode not in ok_codes:
        detail = _error_line(stdout if stderr_to_stdout else (stderr or stdout))
        suffix = f": {detail}" if detail else ""
        message = f"{command[0]}: exit {done.returncode}{suffix}"
        return _failed_tool(
            message, stdout=stdout, stderr=stderr, returncode=done.returncode, keep_output=keep_output
        )  # fmt: skip
    return ToolResult(ok=True, stdout=stdout, error="", returncode=done.returncode, stderr=stderr)  # fmt: skip
