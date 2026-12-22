"""Find the agent-practice-sprawl tool root from this file's location.

A checkout keeps ``rules/`` and ``scripts/agent-practice-sprawl`` at the repository root.
An installed wheel ships ``rules/`` and ``tools/`` inside the ``agent-practice-sprawl``
package, so the same walk finds them there. Callers keep using ``TOOL_ROOT``
and ``SHIM``; both are resolved once, at import.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, TypeGuard

if TYPE_CHECKING:
    from collections.abc import Mapping

_MARKER: Final = Path("rules") / "licenses.toml"
_CONFIG_FILE: Final = "agent-practice-sprawl.toml"
_SIDECAR_ENV: Final = "AGENT_PRACTICE_SIDECAR"
_SIDECAR_FILE: Final = "sidecar.toml"
_POINTER_REL: Final = Path("info") / "agent-practice-sidecar"
_GIT_VARS: Final = frozenset(
    {
        "GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    }
)  # fmt: skip

type SidecarSource = Literal[
    "in-repo", "flag", "env", "git-pointer", "sidecar-toml", "agent-ops-config"
]


class ConfigError(Exception):
    """Raised when Sprawl or sidecar configuration is missing, unreadable or invalid."""


@dataclass(frozen=True)
class Target:
    """Resolved app source root and Sprawl config/state root."""

    app_root: Path
    state_root: Path
    sidecar: Path | None = None
    source: SidecarSource = "in-repo"


def _is_table(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def _resolve_rel(raw: str, base: Path) -> Path:
    path = Path(raw).expanduser()
    return path.resolve() if path.is_absolute() else (base / path).resolve()


def _git_context(start: Path) -> tuple[Path | None, Path | None]:
    """Return ``(toplevel, git_common_dir)`` for ``start``, or ``(None, None)``."""
    env = {k: v for k, v in os.environ.items() if k not in _GIT_VARS}
    try:
        done = subprocess.run(
            ["git", "rev-parse", "--show-toplevel", "--git-common-dir"],
            cwd=start, env=env, capture_output=True, text=True, check=False,
        )  # fmt: skip
    except OSError:
        return None, None
    lines = [line.strip() for line in done.stdout.splitlines() if line.strip()]
    if done.returncode != 0 or len(lines) < 2:
        return None, None
    return Path(lines[0]).resolve(), _resolve_rel(lines[1], start)


def _read_pointer(common_dir: Path) -> Path | None:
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
    resolved = _resolve_rel(raw, common_dir.parent)
    if not resolved.is_dir():
        raise ConfigError(f"sidecar pointer {pointer} targets missing directory {resolved}")  # fmt: skip
    return resolved


def _read_sidecar_toml(sidecar_dir: Path) -> Path:
    """Read ``app_root`` from ``sidecar_dir / sidecar.toml``."""
    path = sidecar_dir / _SIDECAR_FILE
    try:
        data: dict[str, object] = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"cannot read {path}: {error}") from error
    raw = data.get("app_root")
    if raw is None and _is_table(sub := data.get("sidecar")):
        raw = sub.get("app_root")
    if not isinstance(raw, str) or not raw.strip():
        raise ConfigError(f"{path}: missing required string key app_root")
    app = _resolve_rel(raw.strip(), sidecar_dir)
    if not app.is_dir():
        raise ConfigError(f"{path}: app_root is not a directory: {app}")
    return app


def _find_sidecar_dir(start: Path, stop: Path | None) -> Path | None:
    """Walk up from ``start`` to find ``sidecar.toml`` before a standalone config."""
    for folder in (start, *start.parents):
        if (folder / _SIDECAR_FILE).is_file():
            return folder
        if (folder / _CONFIG_FILE).is_file() or folder == stop:
            return None
    return None


def _agent_ops_entries(env: Mapping[str, str]) -> list[tuple[Path, Path]]:
    """Read ``[sidecars.*]`` from ``~/.config/agent-ops/config.toml`` if present."""
    cfg_raw, st_raw = env.get("XDG_CONFIG_HOME", "").strip(), env.get("XDG_STATE_HOME", "").strip()  # fmt: skip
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


def _from_agent_ops(
    start: Path, toplevel: Path | None, common: Path | None, env: Mapping[str, str]
) -> Target | None:
    """Resolve via optional ``[sidecars.*]`` in ``agent-ops/config.toml``."""
    entries = _agent_ops_entries(env)
    main_root = common.parent.resolve() if common and common.name == ".git" else None
    repo_hits = {p for p in (toplevel, main_root, start) if p is not None}
    for repo, sdir in entries:
        if repo in repo_hits:
            return Target(toplevel or start, sdir, sdir, "agent-ops-config")
    for repo, sdir in entries:
        if start == sdir or toplevel == sdir or start.is_relative_to(sdir):
            if not repo.is_dir():
                raise ConfigError(f"agent-ops sidecar {sdir} targets missing repo {repo}")  # fmt: skip
            return Target(repo, sdir, sdir, "agent-ops-config")
    return None


def _app_for_sidecar(sidecar_dir: Path, env: Mapping[str, str]) -> Path:
    """Find ``app_root`` for a known sidecar directory."""
    if (sidecar_dir / _SIDECAR_FILE).is_file():
        return _read_sidecar_toml(sidecar_dir)
    for repo, sdir in _agent_ops_entries(env):
        if sdir == sidecar_dir:
            if not repo.is_dir():
                raise ConfigError(f"agent-ops sidecar {sidecar_dir} targets missing repo {repo}")  # fmt: skip
            return repo
    raise ConfigError(f"sidecar {sidecar_dir} has no {_SIDECAR_FILE} with app_root; pass --root <upstream>")  # fmt: skip


def _explicit_target(
    start: Path, root: Path | None, raw_sidecar: Path, source: SidecarSource,
    toplevel: Path | None, env: Mapping[str, str], *, allow_missing_sidecar: bool,
) -> Target:  # fmt: skip
    sdir = raw_sidecar.expanduser().resolve()
    if not allow_missing_sidecar and not sdir.is_dir():
        raise ConfigError(f"sidecar directory does not exist: {sdir}")
    if start.is_relative_to(sdir) or _find_sidecar_dir(start, toplevel) is not None:
        app = _app_for_sidecar(sdir, env)
    else:
        app = start if root is not None else (toplevel or start)
    return Target(app, sdir, sdir, source)


def resolve_target(
    root: Path | None = None, sidecar: Path | None = None, *,
    env: Mapping[str, str] | None = None, allow_missing_sidecar: bool = False,
) -> Target:  # fmt: skip
    """Resolve ``(app_root, state_root)`` using the 4-tier sidecar contract."""
    environ = os.environ if env is None else env
    given = Path.cwd() if root is None else root
    start = given.resolve() if given.exists() else given.absolute()
    toplevel, common = _git_context(start) if start.is_dir() else (None, None)
    env_val = environ.get(_SIDECAR_ENV, "").strip()
    if sidecar is not None or env_val:
        raw, src = (sidecar, "flag") if sidecar is not None else (Path(env_val), "env")
        return _explicit_target(
            start, root, raw, src, toplevel, environ, allow_missing_sidecar=allow_missing_sidecar,
        )  # fmt: skip
    if common is not None and (pointed := _read_pointer(common)) is not None:
        return Target(toplevel or start, pointed, pointed, "git-pointer")
    if start.is_dir() and (sdir := _find_sidecar_dir(start, toplevel)) is not None:
        return Target(_read_sidecar_toml(sdir), sdir, sdir, "sidecar-toml")
    if start.is_dir() and (ops := _from_agent_ops(start, toplevel, common, environ)):
        return ops
    return Target(given, given)


def tool_root() -> Path:
    """Return the directory that holds ``rules/licenses.toml``."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / _MARKER).is_file():
            return parent
    message = "agent-practice-sprawl tool root not found: no rules/licenses.toml above this file"
    raise RuntimeError(message)


def command_path() -> Path:
    """Return the ``agent-practice-sprawl`` command for messages and the Stop hook.

    A checkout and a built plugin have ``scripts/agent-practice-sprawl`` beside ``rules/``.
    An installed wheel does not. Use the running console script when that
    file exists, then ``agent-practice-sprawl`` on ``PATH``, then the bare name ``agent-practice-sprawl``.
    """
    return resolve_command(
        tool_root(), Path(sys.argv[0]), shutil.which("agent-practice-sprawl")
    )


def resolve_command(root: Path, argv0: Path, on_path: str | None) -> Path:
    """Pick the command from a tool root, ``argv0`` and a ``PATH`` hit.

    Never return ``<root>/scripts/agent-practice-sprawl`` when that file is absent. A
    relative ``argv0`` is resolved only when the resolved file exists.
    """
    shim = root / "scripts" / "agent-practice-sprawl"
    if shim.is_file():
        return shim
    if argv0.name == "agent-practice-sprawl":
        resolved = argv0.resolve()
        if resolved.is_file():
            return resolved
    if on_path is not None:
        return Path(on_path)
    return Path("agent-practice-sprawl")


TOOL_ROOT: Final = tool_root()
SHIM: Final = command_path()
