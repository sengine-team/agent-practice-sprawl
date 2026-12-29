"""Check rejected features, boundary commands and repo hygiene."""

from __future__ import annotations

import configparser
import shlex
import subprocess
import tomllib
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.files import SOURCE_SUFFIXES, listed_files, matches
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.readers.tools import time_left

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Config

CONFIG_ORDER: Final = (
    "pytest.toml",
    ".pytest.toml",
    "pytest.ini",
    ".pytest.ini",
    "pyproject.toml",
    "tox.ini",
    "setup.cfg",
)
ALWAYS_CONFIG: Final = ("pytest.ini", ".pytest.ini")
GIT_TIMEOUT: Final = 30.0
MAX_REASON_CHARS: Final = 200
HYGIENE_NOTE_KEY: Final = "hygiene-note"
_SKIP_PREFIX: Final = "unpushed-commits check skipped: "


def rejected_present(root: Path, cfg: Config) -> dict[str, list[str]]:
    """Map each rejected name to the listed files that still match it.

    Every tracked or untracked-but-not-ignored file counts, tests included.
    Names with no matches are left out.
    """
    files = listed_files(root)
    found: dict[str, list[str]] = {}
    for rejected in cfg.rejected:
        hits = [path for path in files if matches(path, rejected.paths)]
        if hits:
            found[rejected.name] = hits
    return found


def _one_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:MAX_REASON_CHARS]
    return "unknown error"


def run_boundaries(root: Path, cfg: Config, timeout: float = 60) -> dict[str, str]:
    """Run each boundary command and map its name to pass, fail or error.

    Commands run as argv lists with ``root`` as the working directory and no
    shell. A missing executable, a timeout or an OS error is an ``error:``
    result. Each timeout is capped by the thread's ``tool_deadline``; once it
    has passed, the remaining commands are not started. This function never
    raises.
    """
    results: dict[str, str] = {}
    for boundary in cfg.boundaries:
        limit = time_left(timeout)
        if limit <= 0:
            results[boundary.name] = (
                f"error: {boundary.command[0]}: timeout, no time left"
            )
            continue
        try:
            done = subprocess.run(
                list(boundary.command),
                cwd=root,
                capture_output=True,
                check=False,
                timeout=limit,
            )
        except FileNotFoundError:
            results[boundary.name] = f"error: {boundary.command[0]}: not found"
        except subprocess.TimeoutExpired:
            results[boundary.name] = (
                f"error: {boundary.command[0]}: timeout after {limit:g}s"
            )
        except OSError as exc:
            reason = _one_line(exc.strerror or str(exc))
            results[boundary.name] = f"error: {boundary.command[0]}: {reason}"
        else:
            results[boundary.name] = "pass" if done.returncode == 0 else "fail"
    return results


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _positive(value: object) -> bool:
    """Return True when ``value`` is, or parses as, a number above zero."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int | float):
        return value > 0
    if not isinstance(value, str):
        return False
    try:
        return float(value.strip()) > 0
    except ValueError:
        return False


def _addopts_timeout(addopts: object) -> bool | None:
    """Return whether ``addopts`` sets a positive timeout, None when absent.

    The last ``--timeout`` wins, as it does on the pytest command line.
    """
    if is_list(addopts):
        words = [str(item) for item in addopts]
    elif isinstance(addopts, str):
        try:
            words = shlex.split(addopts)
        except ValueError:
            return None
    else:
        return None
    result: bool | None = None
    for index, word in enumerate(words):
        if word.startswith("--timeout="):
            result = _positive(word.partition("=")[2])
        elif word == "--timeout" and index + 1 < len(words):
            result = _positive(words[index + 1])
    return result


def _options_have_timeout(options: dict[str, object]) -> bool:
    """Return True when a pytest option table sets a positive timeout."""
    from_addopts = _addopts_timeout(options.get("addopts"))
    if from_addopts is not None:
        return from_addopts
    return _positive(options.get("timeout"))


def _table(node: object) -> dict[str, object]:
    return node if is_object(node) else {}


def _pyproject_options(data: dict[str, object]) -> dict[str, object] | None:
    """Return pytest's table in a pyproject.toml, None when it has none.

    ``[tool.pytest]`` holds native TOML values and ``[tool.pytest.ini_options]``
    holds the older form. Using both is an error in pytest, which is no
    config here.
    """
    pytest_table = _table(_table(data.get("tool")).get("pytest"))
    native = {k: v for k, v in pytest_table.items() if k != "ini_options"}
    legacy = pytest_table.get("ini_options")
    if native and legacy is not None:
        return {}
    if native:
        return native
    return _table(legacy) if legacy is not None else None


def _parse_config(name: str, text: str) -> dict[str, object] | None:
    """Return the pytest option table in one config file's text.

    None means the file holds no pytest config. pytest.toml, pytest.ini and
    their dot-files are always the config when present, even when empty.
    """
    if name.endswith(".toml"):
        data: dict[str, object] = tomllib.loads(text)
        if name == "pyproject.toml":
            return _pyproject_options(data)
        return _table(data.get("pytest"))
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(text)
    section = "tool:pytest" if name == "setup.cfg" else "pytest"
    if parser.has_section(section):
        return dict(parser.items(section))
    return {} if name in ALWAYS_CONFIG else None


def _candidate(root: Path, name: str) -> dict[str, object] | None:
    """Return the pytest options one file gives, None when it is not the config.

    A file that exists but cannot be read or parsed stops the search with an
    empty table, as pytest stops with an error instead of trying the next file.
    """
    path = root / name
    if not path.is_file():
        return None
    text = _read(path)
    if text is None:
        return {}
    try:
        return _parse_config(name, text)
    except (tomllib.TOMLDecodeError, configparser.Error):
        return {}


def _pytest_options(root: Path) -> dict[str, object] | None:
    """Return the option table of the config file pytest would pick."""
    for name in CONFIG_ORDER:
        found = _candidate(root, name)
        if found is not None:
            return found
    return None


def _pytest_timeout_failure(root: Path, files: list[str]) -> str | None:
    options = _pytest_options(root)
    has_tests = any(PurePosixPath(path).match("test_*.py") for path in files)
    if options is None and not has_tests:
        return None
    if options is not None and _options_have_timeout(options):
        return None
    return "pytest has no timeout"


def _git_text(root: Path, *args: str) -> tuple[int, str] | None:
    """Run git and return (exit code, stdout), or None when it cannot run."""
    limit = time_left(GIT_TIMEOUT)
    if limit <= 0:
        return None
    try:
        done = subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
            timeout=limit,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.returncode, done.stdout.strip()


def _rev_count(root: Path, *args: str) -> int | None:
    done = _git_text(root, "rev-list", "--count", *args)
    if done is None or done[0] != 0:
        return None
    try:
        return int(done[1])
    except ValueError:
        return None


class _Skip(NamedTuple):
    """The unpushed check does not run; ``note`` says why, or None for silence."""

    note: str | None


def _skip_reason(root: Path) -> _Skip | None:
    """Return a skip when the unpushed check cannot run here, else None."""
    head = _git_text(root, "symbolic-ref", "--short", "-q", "HEAD")
    if head is None or head[0] not in (0, 1):
        return _Skip(None)  # git cannot say (not a repo, timeout)
    if head[0] == 1:
        return _Skip(_SKIP_PREFIX + "detached HEAD")
    upstream = _git_text(root, "rev-parse", "--abbrev-ref", "@{upstream}")
    if upstream is None or upstream[0] == 0:
        return None
    remotes = _git_text(root, "remote")
    if remotes is not None and remotes[0] == 0 and not remotes[1]:
        return _Skip(_SKIP_PREFIX + "no remote")
    return _Skip(f"{_SKIP_PREFIX}no upstream for {head[1]}")


def _unpushed(root: Path, limit: int) -> tuple[list[str], str | None]:
    """Return the unpushed-commits failures and any skip note."""
    skip = _skip_reason(root)
    if skip is not None:
        return [], skip.note
    count = _rev_count(root, "@{upstream}..HEAD")
    if count is not None and count > limit:
        return [f"{count} unpushed commits (limit {limit})"], None
    return [], None


class HygieneResult(NamedTuple):
    """Failed hygiene items, and an info note when a check was skipped."""

    failures: list[str]
    note: str | None


def _root_source_failure(files: list[str], cfg: Config) -> str | None:
    limit = cfg.hygiene.max_root_source_files
    if limit is None:
        return None
    allow = set(cfg.hygiene.root_source_allow)
    root_sources = sorted(
        path
        for path in files
        if "/" not in path
        and path not in allow
        and PurePosixPath(path).suffix.lower() in SOURCE_SUFFIXES
        and matches(path, cfg.source)
        and not matches(path, cfg.generated)
        and not matches(path, cfg.vendor)
    )
    if len(root_sources) <= limit:
        return None
    shown = ", ".join(root_sources)
    return (
        f"{len(root_sources)} source files at repo root (max {limit}): "
        f"{shown}; move project code into folders"
    )


def hygiene_check(
    root: Path, cfg: Config, *, state_root: Path | None = None
) -> HygieneResult:
    """Return the failed hygiene items and any skip note."""
    hygiene = cfg.hygiene
    failures = [
        f"missing {name}"
        for name in hygiene.require_files
        if not (root / name).exists()
        and not (state_root is not None and (state_root / name).exists())
    ]
    files: list[str] | None = None
    if hygiene.pytest_timeout or hygiene.max_root_source_files is not None:
        try:
            files = listed_files(root)
        except (OSError, subprocess.SubprocessError):
            files = []
    if hygiene.pytest_timeout and files is not None:
        message = _pytest_timeout_failure(root, files)
        if message:
            failures.append(message)
    if files is not None:
        root_msg = _root_source_failure(files, cfg)
        if root_msg:
            failures.append(root_msg)
    note = None
    limit = hygiene.max_unpushed_commits
    if limit is not None:
        more, note = _unpushed(root, limit)
        failures += more
    return HygieneResult(failures, note)
