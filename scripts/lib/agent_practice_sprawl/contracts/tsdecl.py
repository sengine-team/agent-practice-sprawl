"""TypeScript declaration drift: emitted ``.d.ts`` exports at the merge-base and HEAD.

Each ``[contracts] ts_packages`` folder holds a ``package.json`` and a
``tsconfig.json``. ``tsc`` emits its declarations at HEAD and in a detached
worktree at the merge-base. The exports reachable from the ``types``,
``typings``, ``exports`` or ``main`` entry points are compared per symbol; a
entry that does not map to a source is noted, and one that stopped mapping is a finding. Per symbol, the exported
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
from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.gitcalls import run_git
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.tools import ToolResult, failed, run_tool

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping, Sequence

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
DECLARATIONS: Final = (".d.ts", ".d.mts", ".d.cts")
SCRIPTS: Final = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".mts", ".cts")
SOURCES: Final = (".ts", ".tsx", ".mts", ".cts", ".d.ts")
COMMENT: Final = re.compile(
    r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)"""
    r"|/\*(?s:.*?)\*/|//[^\n]*"
)
OPEN_LIST: Final = re.compile(r"^(?:export|import)\s+(?:type\s+)?\{")
type Decls = dict[str, list[str]]
type Exports = dict[str, str]


def _strip_comments(text: str) -> str:
    """Drop comments, keeping string literals that hold ``//`` or ``/*``."""
    return COMMENT.sub(lambda found: found[1] or "", text)


def statements(text: str) -> Iterator[str]:
    """Top-level statements of a ``.d.ts`` file, each on one normalized line.

    ``tsc`` starts every top-level statement in column 0 and indents its body,
    but not the names of an export list that carried comments.
    """
    current: list[str] = []
    for line in _strip_comments(text).splitlines():
        if not line.strip():
            continue
        unclosed = current and OPEN_LIST.match(current[0]) and not any("}" in part for part in current)  # fmt: skip
        if current and not unclosed and not line[0].isspace() and line[0] not in "})]":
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


class Layout(NamedTuple):
    """Where one tsconfig puts its output, relative to the package."""

    out_dirs: tuple[str, ...] = ()
    root_dir: str | None = None
    files: tuple[str, ...] = ()


def layout(shown: str) -> Layout:
    """The ``Layout`` in ``tsc --showConfig`` output; empty when it cannot be read."""
    try:
        config: object = json.loads(shown)
    except ValueError:
        return Layout()
    if not is_object(config):
        return Layout()
    options = config.get("compilerOptions")
    options = options if is_object(options) else {}
    listed = config.get("files")
    root_dir = options.get("rootDir")
    return Layout(
        tuple(
            posixpath.normpath(value)
            for key in ("declarationDir", "outDir")
            if isinstance(value := options.get(key), str)
        ),
        posixpath.normpath(root_dir) if isinstance(root_dir, str) else None,
        tuple(
            posixpath.normpath(item)
            for item in (listed if is_list(listed) else [])
            if isinstance(item, str)
        ),
    )


class Alternative(NamedTuple):
    """One way a consumer reaches the package: a subpath under some conditions."""

    label: str
    subpath: str
    paths: tuple[str, ...]


class Entry(NamedTuple):
    """What one alternative exports, or ``None`` when its paths map to no source."""

    subpath: str
    paths: tuple[str, ...]
    exports: Exports | None


def map_entries(package_dir: Path, out: Path, config: Layout) -> dict[str, Entry] | str:
    """Every entry point alternative in ``package.json``, by its label.

    A built entry such as ``dist/canvas.d.ts`` is mapped to its one source,
    ``src/canvas.ts`` or ``src/canvas/index.ts``, and from there to the file
    ``tsc`` emitted for it. A string result says why there is nothing to map.
    """
    try:
        manifest: object = json.loads(
            (package_dir / "package.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return "package.json cannot be read"
    if not is_object(manifest):
        return "package.json cannot be read"
    entries: dict[str, Entry] = {}
    for label, subpath, paths in _alternatives(manifest):
        mapped = [
            dts
            for path in paths
            if (dts := _emitted(package_dir, out, config, path)) is not None
        ]
        exports: Exports = {}
        for dts in mapped:
            exports.update(file_exports(dts))
        entries[label] = Entry(subpath, paths, exports if mapped else None)
    return entries or "package.json names no script entry point"


def _alternatives(manifest: Mapping[str, object]) -> Iterator[Alternative]:
    """The ``exports`` alternatives, then the ones the older fields name."""
    exports = manifest.get("exports")
    if is_object(exports) and all(key.startswith(".") for key in exports):
        for subpath, value in exports.items():
            yield from _conditions(subpath, value, ())
    elif exports is not None:
        yield from _conditions(".", exports, ())
    yield from _fields(manifest, has_exports=exports is not None)


def _conditions(
    subpath: str, value: object, chosen: tuple[str, ...]
) -> Iterator[Alternative]:
    """One alternative per condition; a ``types`` condition answers for its siblings.

    A fallback list is one alternative: any of its targets will do. Targets
    that are not code, such as stylesheets and ``./LICENSE``, are left out.
    """
    if is_object(value):
        typed = {k: v for k, v in value.items() if k.split("@")[0] == "types"}
        for condition, inner in (typed or value).items():
            under = chosen if condition in typed else (*chosen, condition)
            yield from _conditions(subpath, inner, under)
        return
    paths = tuple(
        posixpath.normpath(path) for path in _strings(value) if _is_code_target(path)
    )
    if paths:
        suffix = f" ({'.'.join(chosen)})" if chosen else ""
        yield Alternative(f"exports {subpath}{suffix}", subpath, paths)


def _fields(
    manifest: Mapping[str, object], *, has_exports: bool
) -> Iterator[Alternative]:
    """``types`` or ``typings``; with neither and no ``exports``, the older fields."""
    for field in ("types", "typings"):
        if isinstance(value := manifest.get(field), str):
            yield Alternative(field, ".", (posixpath.normpath(value),))
            return
    if has_exports:
        return
    legacy = {
        field: value
        for field in ("main", "module")
        if isinstance(value := manifest.get(field), str)
    }
    for field, value in (legacy or {"index": "index.js"}).items():
        if _is_script(path := posixpath.normpath(value)):
            yield Alternative(field, ".", (path,))


def _strings(value: object) -> list[str]:
    """Every string in an ``exports`` value, through its conditions and fallbacks."""
    if isinstance(value, str):
        return [value]
    if is_object(value):
        return [found for item in value.values() for found in _strings(item)]
    if is_list(value):
        return [found for item in value for found in _strings(item)]
    return []


def _is_code_target(target: str) -> bool:
    """Whether an ``exports`` target is code; unlike ``main`` it names its file."""
    suffix = posixpath.splitext(target)[1]
    return suffix in SCRIPTS or (not suffix and target.endswith("*"))


def _is_script(path: str) -> bool:
    suffix = posixpath.splitext(path)[1]
    return suffix in SCRIPTS or (not suffix and path != ".")


def _stem(path: str) -> str:
    for ending in (*DECLARATIONS, *SCRIPTS):
        if path.endswith(ending):
            return path.removesuffix(ending)
    return path


def _source(package_dir: Path, config: Layout, entry: str) -> str | None:
    """The one source file, without its extension, that builds ``entry``."""
    stem = _stem(entry)
    built = next(
        (
            stem.removeprefix(f"{folder}/")
            for folder in (config.out_dirs or ("dist",))
            if stem.startswith(f"{folder}/")
        ),
        None,
    )
    if built is None:
        wanted = [stem]
    else:
        # A bundler can root its declarations at ``src`` whatever ``rootDir`` says.
        roots = dict.fromkeys((config.root_dir or ".", "src"))
        wanted = [
            posixpath.normpath(posixpath.join(root, path))
            for root in roots
            for path in (built, f"{built}/index")
        ]
    have = [
        path
        for path in dict.fromkeys(wanted)
        for ending in SOURCES
        if (package_dir / f"{path}{ending}").is_file()
    ]
    return have[0] if len(have) == 1 else None


def _emitted(package_dir: Path, out: Path, config: Layout, entry: str) -> Path | None:
    if "*" in entry or (source := _source(package_dir, config, entry)) is None:
        return None
    if config.root_dir:
        roots = [config.root_dir]
    else:
        # TypeScript 6 roots output at the tsconfig; 5 at the sources' common folder.
        inputs = [p for p in config.files if not p.endswith(DECLARATIONS)]
        roots = [".", posixpath.commonpath([posixpath.dirname(p) or "." for p in inputs]) or "."] if inputs else ["."]  # fmt: skip
    for root in roots:
        candidate = out / f"{posixpath.relpath(source, root)}.d.ts"
        if candidate.is_file():
            return candidate
    return None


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


def _lost(base: Mapping[str, Entry], head: Mapping[str, Entry]) -> list[str]:
    """Alternatives that mapped at the merge-base and do not at HEAD.

    One that is new at HEAD counts when it replaced a mapped one of its subpath.
    """
    mapped = {label for label, entry in base.items() if entry.exports is not None}
    replaced = {base[label].subpath for label in mapped if label not in head}
    return [
        label
        for label, entry in head.items()
        if entry.exports is None
        and (label in mapped or (label not in base and entry.subpath in replaced))
    ]


def _union(entries: Iterable[Entry]) -> Exports:
    found: Exports = {}
    for entry in entries:
        found.update(entry.exports or {})
    return found


def _unmapped(base: Mapping[str, Entry], head: Mapping[str, Entry]) -> list[str]:
    """Each alternative that one side could not map, HEAD's first."""
    found = [
        f"{label} -> {', '.join(entry.paths)}"
        for label, entry in head.items()
        if entry.exports is None
    ]
    found += [
        f"{label} -> {', '.join(entry.paths)} at merge-base"
        for label, entry in base.items()
        if entry.exports is None
        and (label not in head or head[label].exports is not None)
    ]
    return found


def compare_entries(
    package: str, base: Mapping[str, Entry], head: Mapping[str, Entry]
) -> tuple[dict[str, int], str | None]:
    """Findings for what maps, and a note when some alternative does not.

    A lost alternative is its own finding; its names are not also reported as
    removed, since they could not be read at HEAD.
    """
    lost = _lost(base, head)
    gone = {head[label].subpath for label in lost}
    old = _union(
        entry
        for label, entry in base.items()
        if label not in lost and (label in head or entry.subpath not in gone)
    )
    found = compare_exports(package, old, _union(head.values()))
    found.update(
        {
            f"{package}{ID_SEP}{label}: no longer maps to one source file": 1
            for label in lost
        }
    )
    missing = _unmapped(base, head)
    if not missing:
        return found, None
    covered = any(entry.exports is not None for entry in head.values())
    how = "partly covered" if covered else "not covered"
    return (
        found,
        f"contract-drift {how} for {package}: cannot map {', '.join(missing)} to one source file",
    )


def _now_required(was: str, now: str) -> bool:
    optional = set(OPTIONAL.findall(was)) - set(OPTIONAL.findall(now))
    loose = OPTIONAL.sub(r"\1:", was)
    return bool(optional) and loose == now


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
) -> tuple[dict[str, int], list[str], list[str]] | ToolResult:
    """Findings, notes and packages not fully covered against ``base``."""
    found: dict[str, int] = {}
    notes: list[str] = []
    uncovered: list[str] = []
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
                counts, note = one
                found.update(counts)
                if note is not None:
                    notes.append(note)
                    uncovered.append(package)
        finally:
            removed = run_git(root, "worktree", "remove", "--force", str(tree))
        if removed is None:
            return failed(f"contract-drift: git worktree removal failed for {tree}")
    return found, notes, uncovered


def _one_package(
    root: Path, tree: Path, package: str, scratch: Path, command: tuple[str, ...]
) -> tuple[dict[str, int], str | None] | ToolResult:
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
            return {}, f"contract-drift not covered for {package}: {entries} at {side}"
        sides.append(entries)
    return compare_entries(package, *sides)
