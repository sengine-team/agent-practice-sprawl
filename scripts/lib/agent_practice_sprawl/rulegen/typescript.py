"""The dependency-cruiser rule file: one ``forbidden`` rule per charted module.

A rule forbids imports from the module into every other module's paths,
except, through ``pathNot``, the ``public`` files (else all files) of the
modules its ``may_import`` allows, and path exceptions.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.rulegen.charter import guidance

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.config import Config, Module

TS_SUFFIXES: Final = frozenset(
    {".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"}
)


def glob_regex(glob: str) -> str:
    """A path glob as a regular expression body, ``**`` spanning folders."""
    out: list[str] = []
    for part in re.split(r"(\*\*/|\*\*|\*)", glob):
        if part == "**/":
            out.append("(?:.*/)?")
        elif part == "**":
            out.append(".*")
        elif part == "*":
            out.append("[^/]*")
        else:
            out.append(re.escape(part).replace("\\/", "/"))
    return "".join(out)


def _any(globs: Sequence[str]) -> str:
    return "^(?:" + "|".join(glob_regex(g) for g in sorted(globs)) + ")$"


def _ts_rule(cfg: Config, module: Module) -> dict[str, object] | None:
    allowed = set(module.may_import or ())
    skip = {module.name, *CHARTERLESS_MODULES}
    others = [g for m in cfg.modules if m.name not in skip for g in m.paths]
    if not others:
        return None
    shown = [
        m.paths if m.public is None else m.public
        for m in cfg.modules
        if m.name in allowed
    ]
    open_globs = [g for globs in shown for g in globs]
    open_globs += [e.import_ for e in module.exceptions if "/" in e.import_]
    to: dict[str, str] = {"path": _any(others)}
    if open_globs:
        to["pathNot"] = _any(open_globs)
    return {
        "comment": guidance(module),
        "from": {"path": _any(module.paths)},
        "name": module.name,
        "severity": "error",
        "to": to,
    }


def render_depcruise(cfg: Config, modules: Sequence[Module]) -> str | None:
    """The ``dependency-cruiser.cjs`` body after the header, or None."""
    rules = [r for m in modules if (r := _ts_rule(cfg, m)) is not None]
    if not rules:
        return None
    body = json.dumps({"forbidden": rules}, indent=2, sort_keys=True)
    return f"module.exports = {body};\n"
