"""TypeScript declaration drift: emitted ``.d.ts`` exports at the merge-base and HEAD.

Each ``[contracts] ts_packages`` folder holds a ``package.json`` and a
``tsconfig.json``. ``tsc`` emits its declarations at HEAD and in a detached
worktree at the merge-base. The exports reachable from the ``types``,
``typings`` or ``exports`` entry points are compared per symbol: the exported
name and its declaration text, with comments and whitespace normalized.
Findings are ``<package>::<symbol>: <message>``; an added export is not one.
``tsc`` is the repo's ``node_modules/.bin/tsc``, else ``npx --no-install tsc``;
``AGENT_PRACTICE_SPRAWL_TSC`` replaces it.
"""

from __future__ import annotations

import json
import posixpath
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.gitcalls import run_git
from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.tools import ToolResult, failed, run_tool

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

TSC_ENV: Final = "AGENT_PRACTICE_SPRAWL_TSC"
TSC_TIMEOUT: Final = 120.0
TSC_CODES: Final = (0, 1, 2)
"""``tsc`` exits 1 or 2 on type errors and still emits declarations."""
MAX_MESSAGE: Final = 160
DECL: Final = re.compile(
    r"^(?:export\s+)?(?:declare\s+)?(?:default\s+)?(?:abstract\s+)?(?:async\s+)?"
    r"(?:function\*?|class|interface|type|enum|const\s+enum|const|let|var|namespace|module)"
    r"\s+([\w$]+)"
)
EXPORT_LIST: Final = re.compile(
    r"^export\s+(?:type\s+)?\{([^}]*)\}(?:\s+from\s+[\"']([^\"']+)[\"'])?"
)
EXPORT_STAR: Final = re.compile(
    r"^export\s+\*(?:\s+as\s+([\w$]+))?\s+from\s+[\"']([^\"']+)[\"']"
)
EXPORT_DEFAULT: Final = re.compile(r"^export\s+default\s+([\w$]+)\s*;?$")
LEAD: Final = re.compile(r"^(?:export\s+)?(?:declare\s+)?")
OPTIONAL: Final = re.compile(r"([\w$]+)\?:")
type Decls = dict[str, list[str]]
type Exports = dict[str, str]


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"^\s*//[^\n]*$", "", text, flags=re.MULTILINE)


def statements(text: str) -> Iterator[str]:
    """Top-level statements of a ``.d.ts`` file, each on one normalized line.

    ``tsc`` starts every top-level statement in column 0 and indents its body.
    """
    current: list[str] = []
    for line in _strip_comments(text).splitlines():
        if not line.strip():
            continue
        if current and not line[0].isspace() and line[0] not in "})]":
            yield " ".join(" ".join(current).split())
            current = []
        current.append(line)
    if current:
        yield " ".join(" ".join(current).split())


def _resolve(dts: Path, spec: str) -> Path | None:
    if not spec.startswith("."):
        return None
    stem = (dts.parent / spec).resolve()
    names = (stem.with_suffix(".d.ts"), stem / "index.d.ts", Path(f"{stem}.d.ts"))
    if spec.endswith(".js"):
        names = (stem.with_suffix(".d.ts"), *names)
    return next((name for name in names if name.is_file()), None)


def file_exports(dts: Path, seen: set[Path] | None = None) -> Exports:
    """Exported name -> declaration text for one ``.d.ts`` file and its re-exports."""
    seen = seen if seen is not None else set()
    if dts in seen:
        return {}
    seen.add(dts)
    decls: Decls = {}
    exported: Exports = {}
    pending: list[tuple[str, str]] = []
    for stmt in statements(dts.read_text(encoding="utf-8", errors="replace")):
        if star := EXPORT_STAR.match(stmt):
            target = _resolve(dts, star[2])
            if star[1]:
                exported[star[1]] = f"* from {star[2]}"
            elif target is not None:
                exported.update(file_exports(target, seen))
        elif listed := EXPORT_LIST.match(stmt):
            _export_list(dts, listed[1], listed[2], exported, pending, seen)
        elif default := EXPORT_DEFAULT.match(stmt):
            pending.append(("default", default[1]))
        elif decl := DECL.match(stmt):
            text = LEAD.sub("", stmt)
            decls.setdefault(decl[1], []).append(text)
            if stmt.startswith("export"):
                name = "default" if stmt.startswith(("export default", "export declare default")) else decl[1]  # fmt: skip
                exported[name] = " ".join(decls[decl[1]])
    for name, local in pending:
        exported[name] = " ".join(decls.get(local, [local]))
    return exported


def _export_list(
    dts: Path,
    names: str,
    spec: str | None,
    exported: Exports,
    pending: list[tuple[str, str]],
    seen: set[Path],
) -> None:
    target = _resolve(dts, spec) if spec else None
    theirs = file_exports(target, seen.copy()) if target is not None else {}
    for item in (part.strip() for part in names.split(",")):
        local, _, alias = item.removeprefix("type ").partition(" as ")
        name = (alias or local).strip()
        if not name:
            continue
        if spec is None:
            pending.append((name, local.strip()))
        else:
            exported[name] = theirs.get(local.strip(), f"{local.strip()} from {spec}")


def entry_points(package_dir: Path, out: Path) -> list[Path]:
    """The emitted ``.d.ts`` files the ``package.json`` entry points name.

    An entry such as ``dist/index.d.ts`` is matched against ``out`` with its
    leading folders dropped one at a time. With no match, every file counts.
    """
    try:
        manifest: object = json.loads(
            (package_dir / "package.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        manifest = None
    found = [
        dts
        for entry in _entry_paths(manifest)
        if (dts := _emitted(out, entry)) is not None
    ]
    return sorted(set(found)) or sorted(out.rglob("*.d.ts"))


def _entry_paths(manifest: object) -> list[str]:
    if not is_object(manifest):
        return []
    paths = [v for k in ("types", "typings") if isinstance(v := manifest.get(k), str)]
    stack: list[object] = [manifest.get("exports")]
    while stack:
        item = stack.pop()
        if isinstance(item, str) and item.endswith(".d.ts"):
            paths.append(item)
        elif is_object(item):
            stack.extend(item.values())
    return paths


def _emitted(out: Path, entry: str) -> Path | None:
    parts = posixpath.normpath(entry).split("/")
    for start in range(len(parts)):
        candidate = out.joinpath(*parts[start:])
        if candidate.is_file():
            return candidate
    return None


def package_exports(package_dir: Path, out: Path) -> Exports:
    """Every export reachable from the package's entry points."""
    found: Exports = {}
    for dts in entry_points(package_dir, out):
        found.update(file_exports(dts))
    return found


def compare_exports(package: str, old: Exports, new: Exports) -> dict[str, int]:
    """Findings for removed, changed or newly required exports."""
    found: dict[str, int] = {}
    for name, was in sorted(old.items()):
        now = new.get(name)
        if now is None:
            message = "removed"
        elif now == was:
            continue
        elif _now_required(was, now):
            message = "now required"
        else:
            message = f"changed: {was} -> {now}"[:MAX_MESSAGE]
        found[f"{package}{ID_SEP}{name}: {message}"] = 1
    return found


def _now_required(was: str, now: str) -> bool:
    optional = set(OPTIONAL.findall(was)) - set(OPTIONAL.findall(now))
    loose = OPTIONAL.sub(r"\1:", was)
    return bool(optional) and loose == now


def tsc_command(root: Path) -> tuple[str, ...]:
    local = root / "node_modules" / ".bin" / "tsc"
    return (str(local),) if local.is_file() else ("npx", "--no-install", "tsc")


def emit(tree: Path, package: str, out: Path, command: tuple[str, ...]) -> ToolResult:
    """Emit the package's declarations from ``tree`` into ``out``."""
    args = ["-p", package, "--declaration", "--emitDeclarationOnly", "--outDir", str(out)]  # fmt: skip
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
) -> tuple[dict[str, int], list[str]] | ToolResult:
    """Findings and notes for every TypeScript package against ``base``."""
    found: dict[str, int] = {}
    notes: list[str] = []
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
                found.update(one)
        finally:
            removed = run_git(root, "worktree", "remove", "--force", str(tree))
        if removed is None:
            return failed(f"contract-drift: git worktree removal failed for {tree}")
    return found, notes


def _one_package(
    root: Path, tree: Path, package: str, scratch: Path, command: tuple[str, ...]
) -> dict[str, int] | ToolResult:
    key = package.strip("/").replace("/", "_") or "root"
    head_out, base_out = scratch / f"{key}-head", scratch / f"{key}-base"
    _link_modules(root, tree, package)
    for where, out in ((root, head_out), (tree, base_out)):
        done = emit(where, package, out, command)
        if not done.ok:
            return done
    old = package_exports(tree / package, base_out)
    new = package_exports(root / package, head_out)
    return compare_exports(package, old, new)
