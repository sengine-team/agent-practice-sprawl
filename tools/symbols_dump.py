"""Print each file's functions, methods and classes, one JSON object per line.

agent-practice-sprawl runs this under ``uv run --no-project --with
tree-sitter-language-pack`` when universal-ctags is not installed. The
arguments are file paths relative to the current folder. Each line is
``{"path", "name", "kind", "line"}`` with a 1-based line, the shape
``architecture.parse_tags`` reads from ctags too. Files in other languages
are skipped. ``--warm`` downloads every grammar it reads, so later runs
work offline. The script imports tree-sitter-language-pack, which the gate
environment does not have, so it lives outside ``scripts/``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import tree_sitter_language_pack as tslp

if TYPE_CHECKING:
    from collections.abc import Sequence

GRAMMARS = ("python", "typescript", "tsx", "javascript", "rust")
LANGUAGES = frozenset(GRAMMARS)
COLD_CACHE = "grammars not cached"
COLD_EXIT = 3
CONTAINERS = frozenset({"Class", "Impl", "Trait", "Interface", "Struct"})
KINDS = {"Class": "class", "Function": "function", "Method": "method"}


def _emit(path: str, items: Sequence[tslp.StructureItem], *, nested: bool) -> None:
    for item in items:
        kind = KINDS.get(str(item.kind))
        if kind is not None:
            kind = "method" if kind == "function" and nested else kind
            line = item.span.start_line + 1
            sys.stdout.write(
                json.dumps(
                    {"path": path, "name": item.name, "kind": kind, "line": line}
                )
                + "\n"
            )
        _emit(path, item.children, nested=str(item.kind) in CONTAINERS)


def _symbols(paths: Sequence[str]) -> None:
    for path in paths:
        language = tslp.detect_language_from_path(path)
        if language not in LANGUAGES:
            continue
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        config = tslp.ProcessConfig(language=language, imports=False, exports=False)
        _emit(path, tslp.process(text, config).structure, nested=False)


def main(argv: Sequence[str]) -> int:
    """List symbols, or with ``--warm`` download every grammar into the cache.

    A grammar that is not cached and cannot be downloaded exits 3 with a
    line agent-practice-sprawl recognises, so it can name the warm command. Both
    ``download`` and ``process`` raise ``DownloadError`` then (checked offline
    with an empty cache and with only the manifest cached, version 1.25.2).
    """
    try:
        if list(argv) == ["--warm"]:
            tslp.download(list(GRAMMARS))
            sys.stdout.write(f"cached grammars: {', '.join(GRAMMARS)}\n")
        else:
            _symbols(argv)
    except tslp.DownloadError as error:
        sys.stderr.write(f"symbols: {COLD_CACHE} ({error})\n")
        return COLD_EXIT
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
