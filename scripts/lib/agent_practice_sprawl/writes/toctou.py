"""Check-then-write races: section ``toctou`` from the shared scan.

``rules/toctou`` matches each guard that tests a path, as
``toctou-<state>-<form>-<language>`` with the path in ``$P``. ``state`` is what
the guarded code may assume: ``absent``, ``present`` or ``access``. In the
``branch`` form the match is the guarded block; in the ``exit`` form the guard
returns early, so the rest of the enclosing function is guarded. A race is a
``write-fs-*`` match of ``rules/writes`` in the guarded lines whose target is
the same expression as the guard's path. The kind of write and the state give
the rule:

- ``toctou-create``: absent, then any write but a delete or a mkdir.
- ``toctou-mkdir``: absent, then a mkdir.
- ``toctou-delete``: present, then a delete.
- ``toctou-replace``: present, then any write but a delete or a mkdir.
- ``toctou-access``: access, then any write.

The key is ``<file>::<rule>::<function>``, or the guard's line outside a
function, so an edit above the function does not move it. A guard on a path
built from a variable that ``mkdtemp`` or a like call bound earlier in the
same function is skipped: no other process shares that folder. A path is
compared as text, after unwrapping ``Path(...)``, ``Path::new(...)`` and
``PathBuf::from(...)`` and a leading ``&``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from agent_practice_sprawl.readers.astgrep import Match

TOCTOU: Final = "toctou"
PREFIX: Final = "toctou-"
_WRITE_PREFIX: Final = "write-fs-"
_FUNC: Final = "func"
_TMP: Final = "tmp"
_STATES: Final = frozenset({"absent", "present", "access"})
_FORMS: Final = frozenset({"branch", "exit"})
_MKDIR: Final = frozenset(
    {
        "mkdir",
        "makedirs",
        "mkdirSync",
        "create_dir",
        "create_dir_all",
        "create_directory",
        "create_directories",
    }
)
_DELETE: Final = frozenset(
    {
        "remove",
        "removedirs",
        "unlink",
        "unlinkSync",
        "rmdir",
        "rmdirSync",
        "rmtree",
        "rm",
        "rmSync",
        "remove_file",
        "remove_dir",
        "remove_dir_all",
        "remove_all",
    }
)
_CALLEE_SPLIT: Final = re.compile(r"\.|::|->")
_WRAPPED: Final = re.compile(
    r"^(?:(?:pathlib\.)?(?:Pure)?Path|(?:std::path::)?Path(?:Buf)?::(?:new|from))\((?P<arg>.*)\)$",
    re.S,
)
_SPACE: Final = re.compile(r"\s+")
FIXES: Final = {
    "toctou-create": 'create it in one step: open with "x" mode, O_CREAT | O_EXCL, '
    'OpenOptions::create_new or { flag: "wx" }',
    "toctou-mkdir": "make it in one step: mkdir(exist_ok=True), "
    "mkdirSync(p, { recursive: true }), create_dir_all or mkdir -p",
    "toctou-delete": "remove it and accept that it may be gone: unlink(missing_ok=True), "
    "catch FileNotFoundError or ENOENT, or rm -f",
    "toctou-access": "open it and handle the error instead of testing access first",
    "toctou-replace": "write a temporary file in the same folder and rename it over the path",
}


@dataclass(frozen=True)
class _Guard:
    path: str
    line: int
    end: int
    state: str
    form: str
    target: str


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    name: str


def normalize(text: str) -> str:
    """A path expression without spaces, a leading ``&`` or a ``Path`` wrapper."""
    text = _SPACE.sub("", text).removeprefix("&")
    while (wrapped := _WRAPPED.match(text)) is not None:
        text = wrapped["arg"].removeprefix("&")
    return text


def operation(callee: str) -> str:
    """``mkdir``, ``delete`` or ``write`` for a write's callee or command name."""
    name = _CALLEE_SPLIT.split(callee)[-1]
    if name in _MKDIR:
        return "mkdir"
    return "delete" if name in _DELETE else "write"


def rule_for(state: str, op: str) -> str | None:
    """The race a write of kind ``op`` makes under a guard of ``state``, if any."""
    if state == "access":
        return "toctou-access"
    if state == "absent":
        return {"mkdir": "toctou-mkdir", "write": "toctou-create"}.get(op)
    return {"delete": "toctou-delete", "write": "toctou-replace"}.get(op)


def written(match: Match) -> frozenset[str]:
    """The normalized path expressions a ``write-fs-*`` match writes."""
    captures = match.captures
    texts = [captures.get("T", ""), captures.get("U", "")]
    command = captures.get("CMD", "")
    if command:
        texts.extend(command.split()[1:])
    return frozenset(normalize(t) for t in texts if t)


def _guard(match: Match) -> _Guard | None:
    parts = match.rule.removeprefix(PREFIX).split("-")
    if len(parts) != 3 or parts[0] not in _STATES or parts[1] not in _FORMS:
        return None
    target = normalize(match.captures.get("P", ""))
    if not target:
        return None
    end = max(match.end_line, match.line)
    return _Guard(match.path, match.line, end, parts[0], parts[1], target)


def _innermost(spans: Iterable[_Span], line: int) -> _Span | None:
    inside = [s for s in spans if s.start <= line <= s.end]
    return min(inside, key=lambda s: s.end - s.start, default=None)


def _is_temporary(
    guard: _Guard, func: _Span | None, temps: Iterable[Match], spans: Sequence[_Span]
) -> bool:
    for temp in temps:
        name = temp.captures.get("V", "")
        if not name or temp.line > guard.line or _innermost(spans, temp.line) != func:
            continue
        if re.search(rf"(?<![\w.]){re.escape(name)}\b", guard.target):
            return True
    return False


def _region(guard: _Guard, func: _Span | None) -> tuple[int, int]:
    if guard.form == "branch":
        return guard.line, guard.end
    return guard.end + 1, func.end if func is not None else 1 << 30


class _File:
    def __init__(self) -> None:
        self.guards: list[_Guard] = []
        self.spans: list[_Span] = []
        self.temps: list[Match] = []
        self.writes: list[Match] = []

    def add(self, match: Match) -> None:
        if match.rule.startswith(_WRITE_PREFIX):
            self.writes.append(match)
            return
        kind = match.rule.removeprefix(PREFIX).split("-", 1)[0]
        if kind == _FUNC:
            end = max(match.end_line, match.line)
            self.spans.append(_Span(match.line, end, match.captures.get("NAME", "")))
        elif kind == _TMP:
            self.temps.append(match)
        elif (guard := _guard(match)) is not None:
            self.guards.append(guard)

    def races(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for guard in self.guards:
            func = _innermost(self.spans, guard.line)
            if _is_temporary(guard, func, self.temps, self.spans):
                continue
            first, last = _region(guard, func)
            rules = {
                rule
                for write in self.writes
                if first <= write.line <= last and guard.target in written(write)
                if (
                    rule := rule_for(
                        guard.state, operation(write.captures.get("F", ""))
                    )
                )
                is not None
            }
            place = func.name if func is not None and func.name else str(guard.line)
            for rule in rules:
                key = f"{guard.path}::{rule}::{place}"
                counts[key] = counts.get(key, 0) + 1
        return counts


def toctou_counts(
    matches: Iterable[Match], skip: Collection[str] = ()
) -> dict[str, int]:
    """Section ``toctou``: each check-then-write race, keyed by file, rule and function.

    Files in ``skip``, such as test files, are not judged.
    """
    files: dict[str, _File] = {}
    for match in matches:
        if match.path in skip or not match.rule.startswith((PREFIX, _WRITE_PREFIX)):
            continue
        files.setdefault(match.path, _File()).add(match)
    counts: dict[str, int] = {}
    for path in sorted(files):
        counts.update(files[path].races())
    return dict(sorted(counts.items()))


def toctou_detail(section: str, ident: str, value: int, was: str) -> str | None:
    """The finding detail for ``toctou``, else ``None``."""
    if section != TOCTOU:
        return None
    rule = ident.split("::")[-2] if ident.count("::") >= 2 else ""
    fix = FIXES.get(rule, "act on the path in one step")
    return f"{value} check-then-write (baseline {was}); another process can change the path between the check and the write. Fix: {fix}"
