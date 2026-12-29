"""Which repo a command measures, and where its config and state live."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.sidecar import (
    SIDECAR_FILE,
    ConfigError,
    agent_ops_entries,
    find_sidecar_dir,
    read_pointer,
    read_sidecar_toml,
    resolve_rel,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
_SIDECAR_ENV: Final = "AGENT_PRACTICE_SIDECAR"
_GIT_VARS: Final = frozenset(
    {
        "GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    }
)  # fmt: skip

type SidecarSource = Literal[
    "in-repo", "flag", "env", "git-pointer", "sidecar-toml", "agent-ops-config"
]


@dataclass(frozen=True)
class Target:
    """Resolved app source root and Sprawl config/state root."""

    app_root: Path
    state_root: Path
    sidecar: Path | None = None
    source: SidecarSource = "in-repo"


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
    return Path(lines[0]).resolve(), resolve_rel(lines[1], start)


def _from_agent_ops(
    start: Path, toplevel: Path | None, common: Path | None, env: Mapping[str, str]
) -> Target | None:
    """Resolve via optional ``[sidecars.*]`` in ``agent-ops/config.toml``."""
    entries = agent_ops_entries(env)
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
    if (sidecar_dir / SIDECAR_FILE).is_file():
        return read_sidecar_toml(sidecar_dir)
    for repo, sdir in agent_ops_entries(env):
        if sdir == sidecar_dir:
            if not repo.is_dir():
                raise ConfigError(f"agent-ops sidecar {sidecar_dir} targets missing repo {repo}")  # fmt: skip
            return repo
    raise ConfigError(f"sidecar {sidecar_dir} has no {SIDECAR_FILE} with app_root; pass --root <upstream>")  # fmt: skip


def _sidecar_folder(given: Path, *, allow_missing: bool) -> Path:
    """The folder a flag or the environment names."""
    folder = given.expanduser().resolve()
    if not allow_missing and not folder.is_dir():
        raise ConfigError(f"sidecar directory does not exist: {folder}")
    return folder


def resolve_target(
    root: Path | None = None, sidecar: Path | None = None, *,
    env: Mapping[str, str] | None = None, allow_missing_sidecar: bool = False,
) -> Target:  # fmt: skip
    """Resolve ``(app_root, state_root)`` using the 4-tier sidecar contract."""
    environ = os.environ if env is None else env
    given = Path.cwd() if root is None else root
    start = given.resolve() if given.exists() else given.absolute()
    toplevel, common = _git_context(start) if start.is_dir() else (None, None)
    if (named := _named_sidecar(sidecar, environ)) is not None:
        raw, src = named
        folder = _sidecar_folder(raw, allow_missing=allow_missing_sidecar)
        inside = start.is_relative_to(folder) or find_sidecar_dir(start, toplevel)
        beside = start if root is not None else (toplevel or start)
        app = _app_for_sidecar(folder, environ) if inside else beside
        return Target(app, folder, folder, src)
    found = _found_sidecar(start, toplevel, common, environ)
    return Target(given, given) if found is None else found


def _named_sidecar(
    sidecar: Path | None, env: Mapping[str, str]
) -> tuple[Path, SidecarSource] | None:
    """The sidecar folder the flag names, else the environment."""
    if sidecar is not None:
        return sidecar, "flag"
    value = env.get(_SIDECAR_ENV, "").strip()
    return (Path(value), "env") if value else None


def _found_sidecar(
    start: Path, toplevel: Path | None, common: Path | None, env: Mapping[str, str]
) -> Target | None:
    """The sidecar that git, a parent folder or the agent-ops config points at."""
    if common is not None and (pointed := read_pointer(common)) is not None:
        return Target(toplevel or start, pointed, pointed, "git-pointer")
    if not start.is_dir():
        return None
    if (folder := find_sidecar_dir(start, toplevel)) is not None:
        return Target(read_sidecar_toml(folder), folder, folder, "sidecar-toml")
    return _from_agent_ops(start, toplevel, common, env)
