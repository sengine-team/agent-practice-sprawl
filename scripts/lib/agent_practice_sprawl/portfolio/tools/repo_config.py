"""The portfolio's config file."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from agent_practice_sprawl.jsonshape import is_list
from agent_practice_sprawl.names import APP
from agent_practice_sprawl.sidecar import ConfigError
from agent_practice_sprawl.userdirs import xdg_folder

CONFIG_NAME: Final = "portfolio.toml"
CONFIG_KEYS: Final = frozenset({"roots", "exclude", "vulnerability_lookup"})


class PortfolioConfigError(ConfigError):
    """Raised when portfolio.toml is missing, unreadable or invalid.

    It is a ``ConfigError``, so ``agent-practice-sprawl`` prints it as one line and exits 2.
    """


@dataclass(frozen=True)
class PortfolioConfig:
    roots: tuple[Path, ...]
    exclude: frozenset[str]
    vulnerability_lookup: bool = True


def default_config() -> Path:
    """``$XDG_CONFIG_HOME/agent-practice-sprawl/portfolio.toml``."""
    return xdg_folder("XDG_CONFIG_HOME", ".config") / APP / CONFIG_NAME


def _string_list(data: dict[str, object], key: str) -> list[str]:
    value = data.get(key, [])
    if not is_list(value) or not all(isinstance(item, str) for item in value):
        raise PortfolioConfigError(f"portfolio.toml: {key} must be a list of strings")
    return [str(item) for item in value]


def load_portfolio_config(path: Path) -> PortfolioConfig:
    """Read ``portfolio.toml``: ``roots``, ``exclude`` and ``vulnerability_lookup``."""
    try:
        data: dict[str, object] = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise PortfolioConfigError(f"cannot read {path}: {error}") from error
    except tomllib.TOMLDecodeError as error:
        raise PortfolioConfigError(f"{path} is not valid TOML: {error}") from error
    unknown = sorted(set(data) - CONFIG_KEYS)
    if unknown:
        raise PortfolioConfigError(f"portfolio.toml: unknown key {', '.join(unknown)}")
    roots = tuple(Path(item).expanduser() for item in _string_list(data, "roots"))
    if not roots:
        raise PortfolioConfigError("portfolio.toml: roots must name a folder")
    lookup = data.get("vulnerability_lookup", True)
    if not isinstance(lookup, bool):
        raise PortfolioConfigError(
            "portfolio.toml: vulnerability_lookup must be true or false"
        )
    exclude = frozenset(_string_list(data, "exclude"))
    return PortfolioConfig(roots, exclude, lookup)
