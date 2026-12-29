"""Which source file emits which declaration file."""

from __future__ import annotations

import json
import posixpath
from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.jsonshape import is_list, is_object

if TYPE_CHECKING:
    from pathlib import Path

DECLARATIONS: Final = (".d.ts", ".d.mts", ".d.cts")
SCRIPTS: Final = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".mts", ".cts")
SOURCES: Final = (".ts", ".tsx", ".mts", ".cts", ".d.ts")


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


def is_script(path: str) -> bool:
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


def emitted_file(
    package_dir: Path, out: Path, config: Layout, entry: str
) -> Path | None:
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
