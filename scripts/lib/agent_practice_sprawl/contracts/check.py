"""Section ``contract-drift``: TypeScript declaration, C++ ABI and generated-artifact drift.

A ``full`` source that warns by default. A new identity is a finding; a gone
one tightens the baseline. A gate that cannot run makes the whole section
``tool-unavailable``, never a pass. With no merge-base, the check fails and the
TypeScript packages keep their stored entries. A package with any entry point
that does not map to a source is skipped with a note and keeps its own.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.contracts.cppabi import library_drift
from agent_practice_sprawl.contracts.generated import PREFIX, Drift, generated_drift
from agent_practice_sprawl.contracts.tsdecl import ts_drift
from agent_practice_sprawl.readers.tool_result import ToolResult

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Contracts

CONTRACT_DRIFT: Final = "contract-drift"
CONTRACT_NOTE_KEY: Final = "contract-drift-note"
CONTRACT_NO_BASE_KEY: Final = "contract-drift-no-base"
NO_BASE: Final = "TypeScript packages were not compared: no merge-base with origin/HEAD, master or main"  # fmt: skip


def contract_drift(
    root: Path, contracts: Contracts, base: str | None
) -> Drift | ToolResult:
    """Run every configured gate; ``base`` is the merge-base, ``None`` when there is none."""
    found: dict[str, int] = {}
    notes: list[str] = []
    carry: list[str] = []
    restored: list[str] = []
    ts_packages = contracts.ts_packages
    if ts_packages and base is None:
        carry.extend(f"{package}{ID_SEP}" for package in ts_packages)
    elif ts_packages and base is not None:
        ts = ts_drift(root, ts_packages, base)
        if isinstance(ts, ToolResult):
            return ts
        found.update(ts[0])
        notes.extend(ts[1])
        carry.extend(f"{package}{ID_SEP}" for package in ts[2])
        restored.extend(ts[3])
    for lib in contracts.cpp_libraries:
        one = library_drift(root, lib)
        if isinstance(one, ToolResult):
            return one
        if isinstance(one, str):
            notes.append(one)
            carry.append(f"{lib.name}{ID_SEP}")
        else:
            found.update(one)
    gen = generated_drift(root, contracts.generated, contracts.generated_timeout, base)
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
