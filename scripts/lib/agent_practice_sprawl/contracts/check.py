"""Section ``contract-drift``: TypeScript declaration, C++ ABI and generated-artifact drift.

A ``full`` source that warns by default. A new identity is a finding; a gone
one tightens the baseline. A gate that cannot run makes the whole section
``tool-unavailable``, never a pass. With no merge-base, the TypeScript
packages are skipped with a note and their stored entries are carried. So is a
package with any entry point that does not map to a source.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.contracts.cppabi import library_drift
from agent_practice_sprawl.contracts.generated import PREFIX, Drift, generated_drift
from agent_practice_sprawl.contracts.tsdecl import ts_drift
from agent_practice_sprawl.readers.tool_result import ToolResult

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.contracts.cppabi import CppLibrary
    from agent_practice_sprawl.contracts.generated import Generator

CONTRACT_DRIFT: Final = "contract-drift"
CONTRACT_NOTE_KEY: Final = "contract-drift-note"
NO_BASE: Final = "contract-drift skipped for TypeScript: no merge-base with origin/HEAD, master or main"  # fmt: skip


def contract_drift(
    root: Path,
    ts_packages: Sequence[str],
    cpp_libraries: Sequence[CppLibrary],
    base: str | None,
    generators: Sequence[Generator] = (),
    generated_timeout: int = 120,
) -> Drift | ToolResult:
    """Run every configured gate; ``base`` is the merge-base, ``None`` when there is none."""
    found: dict[str, int] = {}
    notes: list[str] = []
    carry: list[str] = []
    restored: list[str] = []
    if ts_packages and base is None:
        notes.append(NO_BASE)
        carry.extend(f"{package}{ID_SEP}" for package in ts_packages)
    elif ts_packages and base is not None:
        ts = ts_drift(root, ts_packages, base)
        if isinstance(ts, ToolResult):
            return ts
        found.update(ts[0])
        notes.extend(ts[1])
        carry.extend(f"{package}{ID_SEP}" for package in ts[2])
        restored.extend(ts[3])
    for lib in cpp_libraries:
        one = library_drift(root, lib)
        if isinstance(one, ToolResult):
            return one
        if isinstance(one, str):
            notes.append(one)
            carry.append(f"{lib.name}{ID_SEP}")
        else:
            found.update(one)
    gen = generated_drift(root, generators, generated_timeout, base)
    if isinstance(gen, ToolResult):
        return gen
    found.update(gen.counts)
    return Drift(found, tuple(notes), (*carry, *gen.carry), tuple(restored))


def contract_detail(section: str, ident: str) -> str | None:
    """The finding detail for ``contract-drift``, else ``None``."""
    if section != CONTRACT_DRIFT:
        return None
    if ident.startswith(PREFIX):
        return (
            f"generated file out of date {ident}; regenerate it and commit the result"
        )
    return f"public contract change {ident}; keep the old declaration working or bump the major version"  # fmt: skip
