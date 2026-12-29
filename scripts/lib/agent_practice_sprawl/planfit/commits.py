"""Read files and the config at one commit."""

from __future__ import annotations

import os
import subprocess
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Config

CONFIG_NAME: Final = "agent-practice-sprawl.toml"
GIT_TIMEOUT: Final = 30.0
INHERITED_GIT_VARS: Final = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")


class ReconcileError(Exception):
    """A revision, the toml or git could not be read."""


def git(root: Path, *args: str) -> bytes:
    """Run git in ``root``; raise ReconcileError when it fails."""
    env = {k: v for k, v in os.environ.items() if k not in INHERITED_GIT_VARS}
    try:
        done = subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            check=False,
            timeout=GIT_TIMEOUT,
            env=env,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReconcileError(f"git {args[0]}: {exc}") from exc
    if done.returncode != 0:
        message = done.stderr.decode("utf-8", errors="replace").strip()
        raise ReconcileError(f"git {' '.join(args)}: {message}")
    return done.stdout


def resolve(root: Path, rev: str) -> str:
    """The full commit id of ``rev``."""
    return git(root, "rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}").decode().strip()  # fmt: skip


def config_at(root: Path, sha: str) -> Config:
    """The toml as committed at ``sha``."""
    raw = git(root, "show", f"{sha}:{CONFIG_NAME}")
    try:
        return parse_config(raw.decode("utf-8"))
    except (ConfigError, UnicodeDecodeError) as exc:
        raise ReconcileError(f"{CONFIG_NAME} at {sha[:12]}: {exc}") from exc


def files_at(root: Path, sha: str) -> list[str]:
    raw = git(root, "ls-tree", "-r", "--name-only", "-z", sha)
    return [p.decode("utf-8", errors="replace") for p in raw.split(b"\0") if p]
