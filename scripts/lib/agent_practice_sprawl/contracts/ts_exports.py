"""Read the exports of an emitted ``.d.ts`` file."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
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
    file = _DtsFile(dts, seen)
    for stmt in statements(dts.read_text(encoding="utf-8", errors="replace")):
        file.read(stmt)
    for name, local in file.pending:
        file.exported[name] = " ".join(file.decls.get(local, [local]))
    return file.exported


@dataclass
class _DtsFile:
    """What the statements of one ``.d.ts`` file declare and export so far."""

    dts: Path
    seen: set[Path]
    decls: Decls = field(default_factory=dict)
    exported: Exports = field(default_factory=dict)
    pending: list[tuple[str, str]] = field(default_factory=list)

    def read(self, stmt: str) -> None:
        """Record one statement."""
        if star := EXPORT_STAR.match(stmt):
            self._star(star[1], star[2])
        elif listed := EXPORT_LIST.match(stmt):
            self._listed(listed[1], listed[2])
        elif default := EXPORT_DEFAULT.match(stmt):
            self.pending.append(("default", default[1]))
        elif decl := DECL.match(stmt):
            self._declaration(decl[1], stmt)

    def _star(self, name: str | None, spec: str) -> None:
        target = _resolve(self.dts, spec)
        if name:
            self.exported[name] = f"* from {spec}"
        elif target is not None:
            self.exported.update(file_exports(target, self.seen))

    def _declaration(self, name: str, stmt: str) -> None:
        self.decls.setdefault(name, []).append(LEAD.sub("", stmt))
        if stmt.startswith("export"):
            is_default = stmt.startswith(("export default", "export declare default"))
            self.exported["default" if is_default else name] = " ".join(self.decls[name])  # fmt: skip

    def _listed(self, names: str, spec: str | None) -> None:
        target = _resolve(self.dts, spec) if spec else None
        theirs = file_exports(target, self.seen.copy()) if target is not None else {}
        for item in (part.strip() for part in names.split(",")):
            local, _, alias = item.removeprefix("type ").partition(" as ")
            name = (alias or local).strip()
            if not name:
                continue
            if spec is None:
                self.pending.append((name, local.strip()))
            else:
                self.exported[name] = theirs.get(local.strip(), f"{local.strip()} from {spec}")  # fmt: skip
