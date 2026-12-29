"""C++ ABI drift: ``abidiff`` between a stored base dump and the library built at HEAD.

Sprawl never builds C++. The repo's build writes each ``[contracts]
cpp_libraries`` library; ``abidw`` dumps it with its public headers, and
``abidiff`` compares the stored dump ``.sprawl/abi/<name>.abi`` with it. With
no stored dump, the first run writes one and gives a note, not a pass.

``abidiff`` exit bits decide: bit 3 (8), an incompatible change, gives one
``<name>::<symbol>: incompatible`` per removed or changed function or variable
in its report; bit 2 (4), a compatible change, gives none; bits 0 and 1, a
tool error, make the section ``tool-unavailable``. ``AGENT_PRACTICE_SPRAWL_ABIDW``
and ``AGENT_PRACTICE_SPRAWL_ABIDIFF`` replace the tools.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Final, Protocol

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.readers.tools import run_tool

ABIDW: Final = ("AGENT_PRACTICE_SPRAWL_ABIDW", ("abidw",))
ABIDIFF: Final = ("AGENT_PRACTICE_SPRAWL_ABIDIFF", ("abidiff",))
ABI_DIR: Final = ".sprawl/abi"
ABI_TIMEOUT: Final = 120.0
TOOL_ERROR: Final = 0b11
INCOMPATIBLE: Final = 0b1000
REPORT_LINE: Final = re.compile(r"^\s*\[[DC]\]\s+'(?:function|variable)\s+(.+?)'")


class CppLibrary(Protocol):
    """A ``[contracts] cpp_libraries`` entry, as ``config.CppLibrary`` holds it."""

    @property
    def name(self) -> str: ...
    @property
    def lib(self) -> str: ...
    @property
    def headers(self) -> tuple[str, ...]: ...


def abi_breaks(name: str, report: str) -> dict[str, int]:
    """One ``<name>::<symbol>: incompatible`` per removed or changed symbol."""
    lines = (REPORT_LINE.match(line) for line in report.splitlines())
    return {f"{name}{ID_SEP}{m[1]}: incompatible": 1 for m in lines if m}


def _headers(flag: str, lib: CppLibrary) -> list[str]:
    return [arg for folder in lib.headers for arg in (flag, folder)]


def dump(root: Path, lib: CppLibrary) -> ToolResult:
    """``abidw`` output for the library built at HEAD."""
    if not (root / lib.lib).is_file():
        return failed(f"contract-drift: {lib.name}: {lib.lib} is not built")
    env, default = ABIDW
    return run_tool(env, default, [*_headers("--headers-dir", lib), lib.lib], root, ABI_TIMEOUT)  # fmt: skip


def library_drift(root: Path, lib: CppLibrary) -> dict[str, int] | str | ToolResult:
    """Findings for one library, a note when its base dump was just written, or a failure."""
    head = dump(root, lib)
    if not head.ok:
        return head
    stored = root / ABI_DIR / f"{lib.name}.abi"
    stored.parent.mkdir(parents=True, exist_ok=True)
    try:
        with stored.open("x", encoding="utf-8") as handle:
            handle.write(head.stdout)
    except FileExistsError:
        pass
    else:
        return f"contract-drift: wrote {ABI_DIR}/{lib.name}.abi; {lib.name} is compared from the next run"  # fmt: skip
    with tempfile.TemporaryDirectory(prefix="sprawl-abi-") as scratch:
        head_file = Path(scratch) / f"{lib.name}.abi"
        head_file.write_text(head.stdout, encoding="utf-8")
        env, default = ABIDIFF
        args = [
            *_headers("--headers-dir1", lib),
            *_headers("--headers-dir2", lib),
            str(stored),
            str(head_file),
        ]
        done = run_tool(env, default, args, root, ABI_TIMEOUT, ok_codes=range(32))
    if not done.ok:
        return done
    if done.returncode & TOOL_ERROR:
        return failed(f"abidiff: {lib.name}: tool error, exit {done.returncode}")
    if not done.returncode & INCOMPATIBLE:
        return {}
    found = abi_breaks(lib.name, done.stdout)
    return found or failed(f"abidiff: {lib.name}: incompatible change with no symbol in its report")  # fmt: skip
