"""Shared parts of the tool gates: section names, running a tool, the merge-base.

``apibreaks.py`` holds the API-break gate (``arch-api-break``); ``deadcode.py``
and ``deadpython.py`` hold the dead-code gate (``arch-dead-code`` and
``arch-unused-dependency``). Both are ``full`` sources. A tool that holds its condition but cannot run makes the
source ``tool-unavailable``, never a pass. Pins are exact;
``AGENT_PRACTICE_SPRAWL_<TOOL>`` replaces a command.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.readers.tools import run_tool

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence
    from pathlib import Path

    from agent_practice_sprawl.baseline import Baseline


API_BREAK: Final = "arch-api-break"
DEAD_CODE: Final = "arch-dead-code"
UNUSED_DEPENDENCY: Final = "arch-unused-dependency"
DEAD_SECTIONS: Final = (DEAD_CODE, UNUSED_DEPENDENCY)
API_NOTE_KEY: Final = "arch-api-note"
type Spec = tuple[str, tuple[str, ...]]
TOOL_TIMEOUT: Final = 120.0


class GateOutput(NamedTuple):
    """What a gate measured: ``counts`` is section -> identity -> count.

    ``notes`` are shown but do not skip anything. ``carry`` lists identity
    prefixes whose stored entries are kept because their tool is absent.
    ``skip`` leaves every section in ``counts`` unjudged.
    """

    counts: dict[str, dict[str, int]]
    notes: tuple[str, ...] = ()
    carry: tuple[str, ...] = ()
    skip: bool = False


def gate_parts(
    found: GateOutput, baseline: Baseline | None
) -> tuple[dict[str, dict[str, int]], dict[str, object], tuple[str, ...]]:
    """``(counts, extra, skipped)`` for a gate's source result.

    Counts include each section's stored entries under ``found.carry``, whose
    tool is absent, so they stay as they are. A skip judges no section.
    """
    extra: dict[str, object] = (
        {API_NOTE_KEY: "; ".join(found.notes)} if found.notes else {}
    )
    if found.skip:
        return {}, extra, tuple(found.counts)
    stored = baseline.sections if baseline else {}
    counts = {
        section: ids
        | {
            ident: entry.value
            for ident, entry in stored.get(section, {}).items()
            if ident.startswith(found.carry)
        }
        for section, ids in found.counts.items()
    }
    return counts, extra, ()


def run_gate(
    spec: Spec,
    args: Sequence[str],
    root: Path,
    codes: Collection[int] = (0, 1),
    *,
    merge: bool = False,
) -> ToolResult:
    env, default = spec
    return run_tool(
        env, default, args, root, TOOL_TIMEOUT, ok_codes=codes, stderr_to_stdout=merge
    )


def installed(spec: Spec, program: str) -> bool:
    return bool(os.getenv(spec[0], "")) or shutil.which(program) is not None


def _git(root: Path, *args: str) -> str | None:
    done = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=False
    )
    return done.stdout.strip() or None if done.returncode == 0 else None


def merge_base(root: Path) -> str | None:
    """Return the commit ``HEAD`` shares with the base branch, else ``None``."""
    head = _git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    for ref in (*([head] if head else []), "master", "main"):
        found = _git(root, "merge-base", "HEAD", ref)
        if found:
            return found
    return None


def no_report(done: ToolResult, tool: str) -> ToolResult:
    lines = [line.strip() for line in done.stdout.splitlines() if line.strip()]
    return failed(f"{tool}: {lines[-1] if lines else 'no report'}"[:200])


def toolgate_detail(section: str, ident: str, value: int, was: str) -> str | None:
    """The finding detail for the section, else ``None``."""
    if section == API_BREAK:
        return f"public API break {ident}; keep the old name working or bump the major version"
    if section == DEAD_CODE:
        return f"{ident} is unused ({value} found, baseline {was}); delete it"
    if section == UNUSED_DEPENDENCY:
        return f"dependency {ident} looks unused; remove it, or accept it if it is used"
    return None
