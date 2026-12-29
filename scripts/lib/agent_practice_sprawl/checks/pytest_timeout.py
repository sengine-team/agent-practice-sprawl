"""Whether the repo's pytest config sets a timeout."""

from __future__ import annotations

import configparser
import shlex
import tomllib
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_list, is_object

if TYPE_CHECKING:
    from pathlib import Path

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


def pytest_timeout_failure(root: Path, files: list[str]) -> str | None:
    options = _pytest_options(root)
    has_tests = any(PurePosixPath(path).match("test_*.py") for path in files)
    if options is None and not has_tests:
        return None
    if options is not None and _options_have_timeout(options):
        return None
    return "pytest has no timeout"
