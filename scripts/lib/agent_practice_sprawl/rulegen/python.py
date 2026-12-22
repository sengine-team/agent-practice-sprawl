"""The import-linter rule file: one ``forbidden`` contract per charted module.

A module's packages come from its ``.py`` files: each file's dotted name
counts from the highest folder that still holds an ``__init__.py``, and a
package whose ``__init__.py`` the module owns stands for everything under it.
import-linter 2.17 has no ``broken_contract_guidance`` key, so each
contract's ``name``, which import-linter prints, carries the guidance.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.rulegen.pypackages import INIT, dotted, packages

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from agent_practice_sprawl.config import Config, Module

INDENT: Final = "\n    "
UNMATCHED: Final = "No matches for ignored import"


def _from(glob: str, inits: set[str]) -> str | None:
    if glob.endswith("/**"):
        found = dotted(f"{glob[:-3]}/{INIT}", inits)
        return None if found is None else f"{found[1]}.**"
    found = dotted(glob, inits)
    return None if found is None else found[1]


def _ignores(
    module: Module, own: Sequence[str], tops: set[str], inits: set[str]
) -> list[str]:
    lines: list[str] = []
    for exception in module.exceptions:
        target = exception.import_
        if target.split(".")[0] not in tops or "/" in target or "::" in target:
            continue
        if exception.from_ is None:
            lines += [f"{name}.** -> {target}" for name in own]
        elif (source := _from(exception.from_, inits)) is not None:
            lines.append(f"{source} -> {target}")
    return lines


def _contract(
    module: Module, pkgs: Mapping[str, list[str]], guidance: str, inits: set[str]
) -> str:
    allowed = {module.name, *(module.may_import or ()), *CHARTERLESS_MODULES}
    forbidden = sorted(n for m, ns in pkgs.items() if m not in allowed for n in ns)
    own = pkgs.get(module.name, [])
    if not own or not forbidden:
        return ""
    tops = {n.split(".")[0] for ns in pkgs.values() for n in ns}
    text = (
        f"\n[importlinter:contract:{module.name}]\nname = {_one_line(guidance)}\n"
        f"type = forbidden\nallow_indirect_imports = true\nsource_modules ={INDENT}{INDENT.join(own)}\n"
        f"forbidden_modules ={INDENT}{INDENT.join(forbidden)}\n"
    )
    ignores = _ignores(module, own, tops, inits)
    if ignores:
        text += f"ignore_imports ={INDENT}{INDENT.join(ignores)}\n"
    return text + "unmatched_ignore_imports_alerting = error\n"


def only_unmatched(output: str) -> bool:
    """True when import-linter failed only on ignores matching nothing; banners have no letters."""
    lines = [line for line in output.splitlines() if re.search("[A-Za-z]", line)]
    return bool(lines) and all(UNMATCHED in line for line in lines)


def last_words(output: str, fallback: str) -> str:
    """The last line with letters, such as the error a tool stops on, else ``fallback``."""
    lines = [
        line.strip() for line in output.splitlines() if re.search("[A-Za-z]", line)
    ]
    return lines[-1] if lines else fallback


def _one_line(text: str) -> str:
    """An INI value: one line, with ``%`` doubled for configparser interpolation."""
    return " ".join(text.split()).replace("%", "%%")


def render_importlinter(
    cfg: Config,
    files: Sequence[str],
    owner: Callable[[str], str],
    guidance: Callable[[Module], str],
) -> str | None:
    """The ``importlinter.ini`` body after the header, or None with no contract."""
    pkgs = packages(files, owner)
    inits = {p for p in files if PurePosixPath(p).name == INIT}
    contracts = "".join(
        _contract(m, pkgs, guidance(m), inits)
        for m in cfg.modules
        if m.may_import is not None and m.name not in CHARTERLESS_MODULES
    )
    if not contracts:
        return None
    tops = sorted({n.split(".")[0] for ns in pkgs.values() for n in ns})
    head = f"[importlinter]\nroot_packages ={INDENT}{INDENT.join(tops)}\n"
    return head + contracts
