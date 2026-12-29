"""TypeScript declaration drift: emitted ``.d.ts`` exports at the merge-base and HEAD."""

from __future__ import annotations

import posixpath
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.contracts.ts_compare import Compared, compare_entries
from agent_practice_sprawl.contracts.ts_entries import Entry, map_entries
from agent_practice_sprawl.contracts.ts_layout import layout
from agent_practice_sprawl.readers.gitcalls import run_git
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.readers.tools import run_tool

if TYPE_CHECKING:
    from collections.abc import Sequence

TSC_ENV: Final = "AGENT_PRACTICE_SPRAWL_TSC"
TSC_TIMEOUT: Final = 120.0
TSC_CODES: Final = (0, 1, 2)
"""``tsc`` exits 1 or 2 on type errors and still emits declarations."""


def tsc_command(root: Path) -> tuple[str, ...]:
    local = root / "node_modules" / ".bin" / "tsc"
    return (str(local),) if local.is_file() else ("npx", "--no-install", "tsc")


def emit(tree: Path, package: str, out: Path, command: tuple[str, ...]) -> ToolResult:
    """Emit the package's declarations from ``tree`` into ``out``."""
    args = ["-p", package, "--declaration", "--emitDeclarationOnly", "--outDir", str(out), "--declarationDir", str(out)]  # fmt: skip
    done = run_tool(TSC_ENV, command, args, tree, TSC_TIMEOUT, ok_codes=TSC_CODES)
    if done.ok and not any(out.rglob("*.d.ts")):
        lines = [line for line in done.stdout.splitlines() if line.strip()]
        return failed(f"tsc emitted no declarations for {package}: {lines[-1] if lines else 'no output'}"[:200])  # fmt: skip
    return done


def in_base(root: Path, base: str, package: str) -> bool | None:
    manifest = posixpath.normpath(posixpath.join(package, "package.json"))
    result = run_git(root, "ls-tree", "-z", base, "--", manifest)
    return None if result is None else bool(result)


def _link_modules(root: Path, tree: Path, package: str) -> None:
    """Let the base worktree resolve types from HEAD's installed packages."""
    for folder in (".", package):
        have = root / folder / "node_modules"
        want = tree / folder / "node_modules"
        if have.is_dir() and not want.exists() and want.parent.is_dir():
            want.symlink_to(have.resolve(), target_is_directory=True)


def ts_drift(
    root: Path, packages: Sequence[str], base: str
) -> tuple[dict[str, int], list[str], list[str], list[str]] | ToolResult:
    """Findings, notes, packages not fully covered and restored removals."""
    found: dict[str, int] = {}
    notes: list[str] = []
    uncovered: list[str] = []
    restored: list[str] = []
    command = tsc_command(root)
    with tempfile.TemporaryDirectory(prefix="sprawl-tsdecl-") as scratch:
        tree = Path(scratch) / "base-tree"
        if run_git(root, "worktree", "add", "--detach", str(tree), base) is None:
            return failed(f"contract-drift: git worktree add at {base[:12]} failed")
        try:
            for package in packages:
                present = in_base(root, base, package)
                if present is None:
                    return failed(
                        f"contract-drift: cannot read base manifest for {package}"
                    )
                if not present:
                    notes.append(f"contract-drift skipped for {package}: new since merge-base")  # fmt: skip
                    continue
                one = _one_package(root, tree, package, Path(scratch), command)
                if isinstance(one, ToolResult):
                    return one
                found.update(one.counts)
                restored.extend(one.restored)
                if one.note is not None:
                    notes.append(one.note)
                    uncovered.append(package)
        finally:
            removed = run_git(root, "worktree", "remove", "--force", str(tree))
        if removed is None:
            return failed(f"contract-drift: git worktree removal failed for {tree}")
    return found, notes, uncovered, restored


def _one_package(
    root: Path, tree: Path, package: str, scratch: Path, command: tuple[str, ...]
) -> Compared | ToolResult:
    key = package.strip("/").replace("/", "_") or "root"
    head_out, base_out = scratch / f"{key}-head", scratch / f"{key}-base"
    _link_modules(root, tree, package)
    sides: list[dict[str, Entry]] = []
    for where, out, side in ((tree, base_out, "merge-base"), (root, head_out, "HEAD")):
        done = emit(where, package, out, command)
        if not done.ok:
            return done
        shown = run_tool(TSC_ENV, command, ["-p", package, "--showConfig"], where, TSC_TIMEOUT)  # fmt: skip
        entries = map_entries(where / package, out, layout(shown.stdout))
        if isinstance(entries, str):
            note = f"contract-drift not covered for {package}: {entries} at {side}"
            return Compared({}, note)
        sides.append(entries)
    return compare_entries(package, *sides)
