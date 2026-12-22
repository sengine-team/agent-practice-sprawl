"""The cargo-deny rule files: per crate, a ``[bans] deny`` of every crate it may not use."""

from __future__ import annotations

import json
import re
import tomllib
from collections import Counter
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.rulegen.charter import ASK_OVERSEER, guidance

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Module, Severity

MANIFEST: Final = "Cargo.toml"
STALE: Final = "rules-stale"
SAFE: Final = re.compile(r"[A-Za-z0-9_-]+")


def render_deny(
    module: Module, crates: Mapping[str, str], owner: Callable[[str], str]
) -> str:
    """One crate's ``deny.toml``: bans on every crate its charter does not allow."""
    allowed = {module.name, *(module.may_import or ()), *CHARTERLESS_MODULES}
    excepted = {e.import_ for e in module.exceptions}
    banned = sorted(
        {n for m, n in crates.items() if owner(m) not in allowed and n not in excepted}
    )
    reason = json.dumps(guidance(module))
    lines = "".join(
        f"    {{ crate = {json.dumps(n)}, reason = {reason} }},\n" for n in banned
    )
    return f"[bans]\ndeny = [\n{lines}]\n"


def usable(
    crates: Mapping[str, str], severity: Severity = "warn"
) -> tuple[dict[str, str], list[Finding]]:
    """Crates whose name can name a rule file, and a finding for each other one."""
    count = Counter(crates.values())
    good = {m: n for m, n in crates.items() if SAFE.fullmatch(n) and count[n] == 1}
    fix = f"it gets no deny file; rename the crate, or {ASK_OVERSEER}"
    shared = "is shared by another Cargo.toml"
    odd = "is not only letters, digits, _ and -"
    return good, [
        Finding(STALE, m, f"{m}: crate name {json.dumps(n)} {why}; {fix}", severity)
        for m, n in sorted(crates.items())
        if m not in good
        for why in (shared if count[n] > 1 else odd,)
    ]


def crate_names(root: Path, files: Sequence[str]) -> dict[str, str]:
    """Each listed ``Cargo.toml`` with a ``[package] name``, mapped to that name.

    A manifest that cannot be read or parsed gets no deny file here; the
    native check's ``cargo metadata`` run reports it as ``tool-unavailable``.
    """
    names: dict[str, str] = {}
    for path in files:
        if PurePosixPath(path).name != MANIFEST:
            continue
        try:
            data = tomllib.loads((root / path).read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            continue
        package: object = data.get("package")
        name = package.get("name") if is_object(package) else None
        if isinstance(name, str):
            names[path] = name
    return names
