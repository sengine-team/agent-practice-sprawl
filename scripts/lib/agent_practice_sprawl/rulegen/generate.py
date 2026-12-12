"""Render each language's native rule file from the charters, and find stale ones.

Only modules that set ``may_import`` get a rule, so a charter with none of
the boundary keys adds nothing. The text is deterministic: sorted, no dates.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.edgecheck.rules import owner_of
from agent_practice_sprawl.files import tracked_files
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.rulegen.charter import (
    ASK_OVERSEER,
    HEADER,
    RULES_DIR,
    charted,
    guidance,
)
from agent_practice_sprawl.rulegen.python import render_importlinter
from agent_practice_sprawl.rulegen.rust import SAFE, crate_names, render_deny, usable
from agent_practice_sprawl.rulegen.typescript import TS_SUFFIXES, render_depcruise

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config

IMPORTLINTER: Final = "importlinter.ini"
DEPCRUISE: Final = "dependency-cruiser.cjs"
DENY_DIR: Final = "deny"
STALE: Final = "rules-stale"


def render_rules(
    cfg: Config, files: Sequence[str] = (), crates: Mapping[str, str] | None = None
) -> dict[str, str]:
    """Each rule file's path under ``.agent-practice-sprawl/rules/`` and its text.

    ``files`` are the repo's measured files; ``crates`` maps each crate's
    ``Cargo.toml`` to its package name (see ``crate_names``).
    """
    modules = charted(cfg)
    if not modules:
        return {}
    owner = owner_of(cfg)
    rendered: dict[str, str] = {}
    ini = render_importlinter(cfg, files, owner, guidance)
    if ini is not None:
        rendered[IMPORTLINTER] = f"{HEADER}\n{ini}"
    ts_owners = {owner(p) for p in files if PurePosixPath(p).suffix in TS_SUFFIXES}
    cjs = render_depcruise(cfg, [m for m in modules if m.name in ts_owners])
    if cjs is not None:
        rendered[DEPCRUISE] = f"//{HEADER[1:]}\n{cjs}"
    by_name = {m.name: m for m in modules}
    safe = {m: n for m, n in (crates or {}).items() if SAFE.fullmatch(n)}
    for manifest, name in sorted(usable(crates or {})[0].items()):
        module = by_name.get(owner(manifest))
        if module is not None:
            deny = render_deny(module, safe, owner)
            rendered[f"{DENY_DIR}/{name}.toml"] = f"{HEADER}\n{deny}"
    return dict(sorted(rendered.items()))


def on_disk(root: Path) -> dict[str, str]:
    """The rule files under ``.agent-practice-sprawl/rules/`` now, keyed like ``render_rules``."""
    folder = root / RULES_DIR
    if not folder.is_dir():
        return {}
    return {
        p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def rendered_for(root: Path, cfg: Config, files: Sequence[str]) -> dict[str, str]:
    """``render_rules`` over the repo's files and crates."""
    return render_rules(cfg, files, crate_names(root, files))


def stale_rules(
    root: Path,
    cfg: Config,
    files: Sequence[str] | None = None,
    *,
    state_root: Path | None = None,
) -> list[Finding]:
    """A ``rules-stale`` finding per rule file that differs from what would be written."""
    rules_root = root if state_root is None else state_root
    if not charted(cfg) and not (rules_root / RULES_DIR).is_dir():
        return []
    if files is None:
        files = tracked_files(root, cfg)
    crates = crate_names(root, files)
    want = render_rules(cfg, files, crates)
    have = on_disk(rules_root)
    severity = cfg.section_severity.get(STALE, "warn")
    why = f"differs from what `agent-practice-sprawl rules generate` writes; run it, or {ASK_OVERSEER}"
    return [
        Finding(STALE, f"{RULES_DIR}/{p}", f"{RULES_DIR}/{p} {why}", severity)
        for p in sorted({*want, *have})
        if want.get(p) != have.get(p)
    ] + usable(crates, severity)[1]
