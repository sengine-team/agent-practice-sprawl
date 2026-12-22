"""Measure what landed between two commits: new modules and net lines per module."""

from __future__ import annotations

import os
import re
import subprocess
from itertools import islice
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import ConfigError, parse_config
from agent_practice_sprawl.files import is_source, matches
from agent_practice_sprawl.lines import UNASSIGNED, module_of, module_of_test

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator, Sequence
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


HUNK: Final = re.compile(rb"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")
ESCAPE: Final = re.compile(rb"\\([0-7]{3}|.)")
ESCAPES: Final = {b"t": b"\t", b"n": b"\n", b"r": b"\r", b"a": b"\a", b"b": b"\b", b"f": b"\f", b"v": b"\v"}  # fmt: skip


def _header_path(raw: bytes) -> str | None:
    """The path in a ``---``/``+++`` line, C-unquoted, without its ``a/``/``b/``."""
    raw = raw[4:].rstrip(b"\t")
    if raw == b"/dev/null":
        return None
    if raw.startswith(b'"') and raw.endswith(b'"'):
        raw = ESCAPE.sub(
            lambda m: (
                bytes([int(m[1], 8)]) if len(m[1]) == 3 else ESCAPES.get(m[1], m[1])
            ),
            raw[1:-1],
        )
    return raw[2:].decode("utf-8", errors="replace")


def _hunks(out: bytes) -> Iterator[tuple[str, list[bytes]]]:
    """``(path, changed lines)`` per hunk of ``git diff -U0`` output."""
    old = new = None
    lines = iter(out.split(b"\n"))
    for line in lines:
        if line.startswith(b"--- "):
            old = _header_path(line)
        elif line.startswith(b"+++ "):
            new = _header_path(line)
        elif (hunk := HUNK.match(line)) and (path := new or old):
            want = int(hunk[1] or 1) + int(hunk[2] or 1)
            body = [b for b in islice(lines, want) if not b.startswith(b"\\")]
            while len(body) < want and (more := next(lines, None)) is not None:
                if not more.startswith(b"\\"):
                    body.append(more)
            yield path, body


def changed_lines(root: Path, base: str, head: str) -> list[tuple[str, int, int]]:
    """``(path, added, deleted)`` non-blank lines per changed text file, the
    way ``check`` counts lines. The path is at head, or at base when deleted.
    Renames count only their edited lines; binary files have no hunks."""
    out = git(root, "diff", "-U0", "-M", "--no-color", "--no-ext-diff", "--no-textconv",
              "--src-prefix=a/", "--dst-prefix=b/", base, head)  # fmt: skip
    per: dict[str, tuple[int, int]] = {}
    for path, body in _hunks(out):
        added, deleted = per.get(path, (0, 0))
        added += sum(1 for b in body if b[:1] == b"+" and b[1:].strip())
        deleted += sum(1 for b in body if b[:1] == b"-" and b[1:].strip())
        per[path] = (added, deleted)
    return [(path, a, d) for path, (a, d) in per.items()]


def owner(cfg: Config, path: str) -> str | None:
    """The module a path counts toward: its test module for a test file,
    its module for source, None for docs, generated, vendor and lock files."""
    if matches(path, cfg.tests):
        return module_of_test(cfg, path)
    if is_source(path, cfg):
        name = module_of(cfg, path)
        return None if name == UNASSIGNED else name
    return None


def net_lines(
    cfg: Config, stats: Iterable[tuple[str, int, int]], names: Collection[str]
) -> tuple[int, dict[str, int]]:
    """Net lines summed over the named modules, and per module for every module."""
    per: dict[str, int] = {m.name: 0 for m in cfg.modules}
    for path, added, deleted in stats:
        name = owner(cfg, path)
        if name is not None:
            per[name] = per.get(name, 0) + added - deleted
    return sum(per.get(name, 0) for name in names), per


def new_modules(
    base: Config, head: Config, base_files: Sequence[str], head_files: Sequence[str]
) -> tuple[str, ...]:
    """Module names at head not at base, without the names a split created.

    A split claims at least one file that existed at base, and all such files
    belonged at base to a single module. A name whose files are all new is new,
    even when a base catch-all glob covered its paths.
    """
    before = {m.name for m in base.modules}
    existed = frozenset(base_files)
    found: list[str] = []
    for module in head.modules:
        if module.name in before:
            continue
        claimed = [
            p for p in head_files if p in existed and owner(head, p) == module.name
        ]
        parents = {owner(base, p) for p in claimed}
        if len(parents) != 1 or None in parents:
            found.append(module.name)
    return tuple(found)
