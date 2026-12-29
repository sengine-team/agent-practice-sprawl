"""The import-linter rule file: one ``forbidden`` contract per charted module.

A module's packages come from its ``.py`` files: each file's dotted name
counts from the highest folder that still holds an ``__init__.py``, and a
package whose ``__init__.py`` the module owns stands for everything under it.
When another module owns a file there, the package stands for its ``__init__.py``
alone, and the contract lists modules one by one with ``as_packages = false``.
import-linter 2.17 has no ``broken_contract_guidance`` key, so each
contract's ``name``, which import-linter prints, carries the guidance.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.rulegen.pypackages import INIT, Packages, dotted, packages

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from agent_practice_sprawl.config import Config, Module

INDENT: Final = "\n    "
UNMATCHED: Final = "No matches for ignored import"


def _from(glob: str, inits: set[str]) -> str | None:
    if glob.endswith("/**"):
        found = dotted(f"{glob[:-3]}/{INIT}", inits)
        return None if found is None else f"{found[1]}.**"
    found = dotted(glob, inits)
    return None if found is None else found[1]


def _tops(pkgs: Packages) -> set[str]:
    return {name.split(".")[0] for names in pkgs.names.values() for name in names}


def _ignores(module: Module, pkgs: Packages, inits: set[str]) -> list[str]:
    own = pkgs.names[module.name]
    tops = _tops(pkgs)
    lines: list[str] = []
    for exception in module.exceptions:
        target = exception.import_
        if target.split(".")[0] not in tops or "/" in target or "::" in target:
            continue
        if exception.from_ is None:
            sources = (n if n in pkgs.split else f"{n}.**" for n in own)
            lines += [f"{source} -> {target}" for source in sources]
        elif (source := _from(exception.from_, inits)) is not None:
            lines.append(f"{source} -> {target}")
    return lines


def _contract(module: Module, pkgs: Packages, guidance: str, inits: set[str]) -> str:
    allowed = {module.name, *(module.may_import or ()), *CHARTERLESS_MODULES}
    forbidden = sorted(
        n for m, ns in pkgs.names.items() if m not in allowed for n in ns
    )
    own = pkgs.names.get(module.name, [])
    if not own or not forbidden:
        return ""
    as_packages = ""
    if not pkgs.split.isdisjoint([*own, *forbidden]):
        as_packages = "as_packages = false\n"
        own, forbidden = pkgs.exact(own), pkgs.exact(forbidden)
    text = (
        f"\n[importlinter:contract:{module.name}]\nname = {_one_line(guidance)}\n"
        f"type = forbidden\n{as_packages}allow_indirect_imports = true\nsource_modules ={INDENT}{INDENT.join(own)}\n"
        f"forbidden_modules ={INDENT}{INDENT.join(forbidden)}\n"
    )
    ignores = _ignores(module, pkgs, inits)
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
    head = (
        f"[importlinter]\nroot_packages ={INDENT}{INDENT.join(sorted(_tops(pkgs)))}\n"
    )
    return head + contracts
