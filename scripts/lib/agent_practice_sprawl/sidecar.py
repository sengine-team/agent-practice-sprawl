"""Read the files that link an app repo to its sidecar repo."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Final, TypeGuard

from agent_practice_sprawl.userdirs import STATE_HOME_ENV

if TYPE_CHECKING:
    from collections.abc import Mapping
_CONFIG_FILE: Final = "agent-practice-sprawl.toml"
SIDECAR_FILE: Final = "sidecar.toml"
_POINTER_REL: Final = Path("info") / "agent-practice-sidecar"


class ConfigError(Exception):
    """Raised when Sprawl or sidecar configuration is missing, unreadable or invalid."""


def _is_table(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def resolve_rel(raw: str, base: Path) -> Path:
    path = Path(raw).expanduser()
    return path.resolve() if path.is_absolute() else (base / path).resolve()


def read_pointer(common_dir: Path) -> Path | None:
    """Read ``<git-common-dir>/info/agent-practice-sidecar`` when present."""
    pointer = common_dir / _POINTER_REL
    if not pointer.is_file():
        return None
    try:
        lines = pointer.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"cannot read sidecar pointer {pointer}: {error}") from error
    raw = next((s for ln in lines if (s := ln.strip()) and not s.startswith("#")), "")
    if not raw:
        raise ConfigError(f"sidecar pointer {pointer} is empty")
    resolved = resolve_rel(raw, common_dir.parent)
    if not resolved.is_dir():
        raise ConfigError(f"sidecar pointer {pointer} targets missing directory {resolved}")  # fmt: skip
    return resolved


def read_sidecar_toml(sidecar_dir: Path) -> Path:
    """Read ``app_root`` from ``sidecar_dir / sidecar.toml``."""
    path = sidecar_dir / SIDECAR_FILE
    try:
        data: dict[str, object] = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"cannot read {path}: {error}") from error
    raw = data.get("app_root")
    if raw is None and _is_table(sub := data.get("sidecar")):
        raw = sub.get("app_root")
    if not isinstance(raw, str) or not raw.strip():
        raise ConfigError(f"{path}: missing required string key app_root")
    app = resolve_rel(raw.strip(), sidecar_dir)
    if not app.is_dir():
        raise ConfigError(f"{path}: app_root is not a directory: {app}")
    return app


def find_sidecar_dir(start: Path, stop: Path | None) -> Path | None:
    """Walk up from ``start`` to find ``sidecar.toml`` before a standalone config."""
    for folder in (start, *start.parents):
        if (folder / SIDECAR_FILE).is_file():
            return folder
        if (folder / _CONFIG_FILE).is_file() or folder == stop:
            return None
    return None


def agent_ops_entries(env: Mapping[str, str]) -> list[tuple[Path, Path]]:
    """Read ``[sidecars.*]`` from ``~/.config/agent-ops/config.toml`` if present."""
    cfg_raw, st_raw = env.get("XDG_CONFIG_HOME", "").strip(), env.get(STATE_HOME_ENV, "").strip()  # fmt: skip
    cfg_path = (Path(cfg_raw) if cfg_raw else Path.home() / ".config") / "agent-ops" / "config.toml"  # fmt: skip
    st_base = (Path(st_raw) if st_raw else Path.home() / ".local" / "state") / "agent-ops" / "sidecars"  # fmt: skip
    if not cfg_path.is_file():
        return []
    try:
        parsed: dict[str, object] = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return []
    raw_map = parsed.get("sidecars")
    if not _is_table(raw_map):
        return []
    entries: list[tuple[Path, Path]] = []
    for name, item in raw_map.items():
        if not name.strip() or not _is_table(item):
            continue
        repo_raw, dir_raw = item.get("repo"), item.get("dir")
        if not isinstance(repo_raw, str) or not repo_raw.strip():
            continue
        sdir = (
            Path(dir_raw.strip()).expanduser().resolve()
            if isinstance(dir_raw, str) and dir_raw.strip()
            else (st_base / name.strip()).resolve()
        )
        entries.append((Path(repo_raw.strip()).expanduser().resolve(), sdir))
    return entries
