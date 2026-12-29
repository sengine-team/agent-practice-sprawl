"""Read the exports of an emitted ``.d.ts`` file."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Iterator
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
