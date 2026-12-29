"""Measure what landed between two commits: new modules and net lines per module."""

from __future__ import annotations

import re
from itertools import islice
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import is_source, matches
from agent_practice_sprawl.lines import UNASSIGNED, module_of, module_of_test
from agent_practice_sprawl.names import NO_FILE
from agent_practice_sprawl.planfit.commits import git

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator, Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config


HUNK: Final = re.compile(rb"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")
ESCAPE: Final = re.compile(rb"\\([0-7]{3}|.)")
ESCAPES: Final = {b"t": b"\t", b"n": b"\n", b"r": b"\r", b"a": b"\a", b"b": b"\b", b"f": b"\f", b"v": b"\v"}  # fmt: skip


def _header_path(raw: bytes) -> str | None:
    """The path in a ``---``/``+++`` line, C-unquoted, without its ``a/``/``b/``."""
    raw = raw[4:].rstrip(b"\t")
    if raw == NO_FILE.encode():
        return None
    if raw.startswith(b'"') and raw.endswith(b'"'):
        raw = ESCAPE.sub(
            lambda m: (
                bytes([int(m[1], 8)]) if len(m[1]) == 3 else ESCAPES.get(m[1], m[1])
            ),
            raw[1:-1],
        )
    return raw[2:].decode("utf-8", errors="replace")


def _hunk_body(lines: Iterator[bytes], want: int) -> list[bytes]:
    """The next ``want`` lines, passing over ``\\ No newline`` notes."""
    return list(islice((b for b in lines if not b.startswith(b"\\")), want))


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
            yield path, _hunk_body(lines, int(hunk[1] or 1) + int(hunk[2] or 1))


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
