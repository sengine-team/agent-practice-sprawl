"""Generated-artifact drift: rerun each ``[contracts] generated`` command in scratch.

The command runs in a detached worktree at HEAD carrying the working-tree
changes, with its committed outputs removed first, so it never touches the
checkout and a file it no longer writes shows. Each output is compared with
the checkout's copy byte for byte after normalizing line endings. Findings
are ``generated:<name>::<path>: stale|missing|orphan``. A command that fails,
times out or cannot start makes the section ``tool-unavailable``.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Final, NamedTuple, Protocol

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.files import matches
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.readers.tools import time_left

if TYPE_CHECKING:
    from collections.abc import Sequence

PREFIX: Final = "generated:"


class Generator(Protocol):
    """A ``[contracts] generated`` entry, as ``config.Generator`` holds it."""

    @property
    def name(self) -> str: ...
    @property
    def command(self) -> tuple[str, ...]: ...
    @property
    def outputs(self) -> tuple[str, ...]: ...
    @property
    def inputs(self) -> tuple[str, ...]: ...
    @property
    def tier(self) -> str: ...


class Drift(NamedTuple):
    """Findings, notes, and identity prefixes whose stored entries are kept.

    ``restored`` names stored identities to drop even under a kept prefix.
    """

    counts: dict[str, int]
    notes: tuple[str, ...] = ()
    carry: tuple[str, ...] = ()
    restored: tuple[str, ...] = ()


def _git(root: Path, *args: str) -> list[str] | None:
    done = subprocess.run(["git", *args, "-z"], cwd=root, capture_output=True, check=False)  # fmt: skip
    return None if done.returncode else [p for p in done.stdout.decode().split("\0") if p]  # fmt: skip


def _files(root: Path) -> list[str]:
    listed = _git(root, "ls-files", "--cached", "--others", "--exclude-standard") or []
    return [path for path in dict.fromkeys(listed) if (root / path).is_file()]


def _touched(root: Path, base: str, globs: Sequence[str]) -> bool:
    changed = (_git(root, "diff", "--name-only", base) or []) + (_git(root, "ls-files", "--others", "--exclude-standard") or [])  # fmt: skip
    return any(matches(path, globs) for path in changed)


def _sync(root: Path, tree: Path) -> None:
    """Copy the working-tree changes over the HEAD worktree."""
    changed = (_git(root, "diff", "--name-only", "HEAD") or []) + (_git(root, "ls-files", "--others", "--exclude-standard") or [])  # fmt: skip
    for path in changed:
        src, dst = root / path, tree / path
        if src.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
        else:
            dst.unlink(missing_ok=True)


def _run(gen: Generator, tree: Path, timeout: int) -> ToolResult | None:
    where = f"contract-drift: generator {gen.name}"
    try:
        done = subprocess.run(list(gen.command), cwd=tree, capture_output=True, check=False, timeout=max(time_left(timeout), 1))  # fmt: skip
    except subprocess.TimeoutExpired:
        return failed(f"{where} timed out after {timeout}s")
    except OSError as exc:
        return failed(f"{where} could not start: {exc.strerror or exc}")
    if done.returncode:
        tail = done.stderr.decode(errors="replace").strip().splitlines()
        return failed(f"{where} failed with exit {done.returncode}: {tail[-1] if tail else ''}"[:200])  # fmt: skip
    return None


def _read(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def _one(root: Path, gen: Generator, timeout: int, scratch: Path) -> dict[str, int] | ToolResult:  # fmt: skip
    tree = scratch / gen.name
    added = subprocess.run(["git", "worktree", "add", "--detach", str(tree), "HEAD"], cwd=root, capture_output=True, check=False)  # fmt: skip
    if added.returncode:
        return failed(
            f"contract-drift: git worktree add for generator {gen.name} failed"
        )
    try:
        _sync(root, tree)
        committed = {p for p in _files(root) if matches(p, gen.outputs)}
        for path in committed:
            (tree / path).unlink(missing_ok=True)
        if (error := _run(gen, tree, timeout)) is not None:
            return error
        fresh = {p for p in _files(tree) if matches(p, gen.outputs)}
        key = f"{PREFIX}{gen.name}{ID_SEP}"
        found = {f"{key}{p}: missing": 1 for p in fresh - committed}
        found.update({f"{key}{p}: orphan": 1 for p in committed - fresh})
        stale = (p for p in fresh & committed if _read(tree / p) != _read(root / p))
        found.update({f"{key}{p}: stale": 1 for p in stale})
        return found
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", str(tree)], cwd=root, capture_output=True, check=False)  # fmt: skip


def generated_drift(
    root: Path,
    generators: Sequence[Generator],
    timeout: int,
    base: str | None,
    *,
    full: bool = True,
) -> Drift | ToolResult:
    """Findings for every generator; ``base`` lets one with ``inputs`` be skipped."""
    found: dict[str, int] = {}
    carry: list[str] = []
    with tempfile.TemporaryDirectory(prefix="sprawl-generated-") as scratch:
        for gen in generators:
            untouched = bool(gen.inputs) and base is not None and not _touched(root, base, (*gen.inputs, *gen.outputs))  # fmt: skip
            if (gen.tier == "full" and not full) or untouched:
                carry.append(f"{PREFIX}{gen.name}{ID_SEP}")
                continue
            one = _one(root, gen, timeout, Path(scratch))
            if isinstance(one, ToolResult):
                return one
            found.update(one)
    return Drift(found, (), tuple(carry))
