"""Which repo a hook event is about, and whether it opted in."""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.commands import common
from agent_practice_sprawl.names import CONFIG, MARKER, STATE
from agent_practice_sprawl.sidecar import ConfigError
from agent_practice_sprawl.target import resolve_target

if TYPE_CHECKING:
    from collections.abc import Mapping

REFUSAL: Final = "agent-practice-sprawl: refusing tracked opt-in marker"


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, check=False
    )


def repo_root(cwd: Path) -> Path | None:
    """Return the top of the git work tree holding ``cwd``, or None outside one."""
    try:
        done = _git(cwd, "rev-parse", "--show-toplevel")
    except OSError:
        return None
    if done.returncode != 0:
        return None
    top = os.fsdecode(done.stdout).strip()
    return Path(top) if top else None


def _tracked(root: Path, rel: str) -> bool:
    return bool(_git(root, "ls-files", "-z", "--", rel).stdout)


def tree_hash(root: Path, *, state_root: Path | None = None) -> str:
    """Hash approval context, git status, the diff and untracked, unignored files."""
    digest = hashlib.sha256()
    digest.update(common.approval_context_for(root, state_root).encode())
    digest.update(b"\0")
    for args in (("status", "--porcelain=v1", "-z"), ("diff", "--binary", "HEAD")):
        done = _git(root, *args)
        digest.update(f"{' '.join(args)}\0{done.returncode}\0".encode())
        digest.update(done.stdout)
    untracked = _git(root, "ls-files", "-o", "--exclude-standard", "-z").stdout
    for raw in sorted(p for p in untracked.split(b"\0") if p):
        digest.update(b"file\0" + raw + b"\0")
        path = root / os.fsdecode(raw)
        try:
            content = path.read_bytes()
        except OSError as error:
            content = f"<unreadable: {type(error).__name__}>".encode()
        digest.update(f"{len(content)}\0".encode() + content)
    if state_root is not None and state_root.resolve() != root.resolve():
        for rel in (CONFIG, f"{STATE}/baseline.json"):
            target = state_root / rel
            data = target.read_bytes() if target.is_file() else b""
            digest.update(f"sidecar\0{rel}\0{len(data)}\0".encode() + data)
    return digest.hexdigest()


def _event_cwd(event: Mapping[str, object]) -> Path:
    cwd = event.get("cwd")
    return Path(cwd) if isinstance(cwd, str) and cwd else Path.cwd()


def _opt_in_marker(root: Path | None) -> Path | None:
    """The opt-in marker of the repo at ``root``, or None when it has none."""
    if root is None:
        return None
    marker = root / MARKER
    return marker if marker.is_file() else None


def hook_roots(event: Mapping[str, object]) -> tuple[Path, Path] | str | None:
    """Resolve ``(app_root, state_root)`` for an opted-in repo, error message, or None."""
    try:
        target = resolve_target(_event_cwd(event))
    except ConfigError as error:
        return f"agent-practice-sprawl: {error}"
    root = repo_root(target.app_root)
    state_root = target.state_root if target.sidecar is not None else root
    marker = _opt_in_marker(state_root)
    if root is None or state_root is None or marker is None:
        return None
    if repo_root(state_root) is not None and _tracked(state_root, marker.relative_to(state_root).as_posix()):  # fmt: skip
        return REFUSAL
    return root, state_root
