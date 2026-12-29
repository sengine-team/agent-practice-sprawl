"""List what changed in the config and the baseline since ``HEAD``."""

from __future__ import annotations

import json
import tomllib
from typing import TYPE_CHECKING

from agent_practice_sprawl.baseline import (
    BASELINE_PATH,
    Baseline,
    BaselineError,
    load_baseline,
    parse_baseline,
)
from agent_practice_sprawl.findings import Finding, sort_key
from agent_practice_sprawl.inspect.leftovers import first_seen_changes
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.readers.gitcalls import run_git

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path


def _named_tables(tables: list[dict[str, object]]) -> Iterator[tuple[str, object]]:
    """Each table under its name or ``[[exception]]`` edge, else its position."""
    for index, table in enumerate(tables):
        key = "name" if "name" in table else "edge"
        name = table.get(key)
        label = name if isinstance(name, str) else str(index)
        yield label, {k: v for k, v in table.items() if k != key}


def _flatten(node: object, prefix: str, out: dict[str, str]) -> None:
    """Flatten TOML into key paths. Arrays of tables use the name, or the
    ``[[exception]]`` edge, else the position."""
    tables = [item for item in node if is_object(item)] if is_list(node) else []
    if is_object(node):
        children: Iterable[tuple[str, object]] = node.items()
    elif is_list(node) and tables and len(tables) == len(node):
        children = _named_tables(tables)
    else:
        out[prefix] = json.dumps(node, sort_keys=True, default=str)
        return
    for key, value in children:
        _flatten(value, f"{prefix}.{key}" if prefix else key, out)


def _toml_keys(text: str | None) -> dict[str, str]:
    if not text:
        return {}
    try:
        data: dict[str, object] = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {CONFIG: json.dumps("unparseable")}
    out: dict[str, str] = {}
    _flatten(data, "", out)
    return out


def _head_text(root: Path, path: str) -> str | None:
    # ``./`` makes git read the path from ``root``, not from the repo top.
    out = run_git(root, "show", f"HEAD:./{path}")
    return None if out is None else out.decode("utf-8", errors="replace")


def _change(identity: str, was: object, now: object) -> Finding:
    return Finding("config-change", identity, f"{was} -> {now}", "warn")


def _baseline_changes(root: Path) -> list[Finding]:
    head_text = _head_text(root, BASELINE_PATH.as_posix())
    if head_text is None:
        return []
    try:
        current = load_baseline(root)
    except BaselineError as error:
        return [Finding("config-change", "baseline", f"unreadable: {error}", "warn")]
    try:
        head = parse_baseline(head_text) if head_text else Baseline(sections={})
    except BaselineError:
        head = Baseline(sections={})
    changes = first_seen_changes(head.first_seen, current.first_seen)
    findings = [_change(*change) for change in changes]
    for section, ids in current.sections.items():
        before = head.sections.get(section, {})
        for ident, entry in ids.items():
            old = before.get(ident)
            if old is None or entry.value > old.value:
                was = "none" if old is None else old.value
                where = f"baseline:{section}/{ident}"
                findings.append(_change(where, was, entry.value))
    return findings


def _toml_changes(root: Path) -> list[Finding]:
    try:
        current_text: str | None = (root / CONFIG).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        current_text = None
    head_text = _head_text(root, CONFIG)
    if head_text is None:
        return []
    before = _toml_keys(head_text)
    after = _toml_keys(current_text)
    return [
        _change(key, before.get(key, "none"), after.get(key, "none"))
        for key in before.keys() | after.keys()
        if before.get(key) != after.get(key)
    ]


def config_changes(root: Path) -> list[Finding]:
    """Warn on every agent-practice-sprawl.toml key path and baseline entry changed since HEAD.

    Baseline entries count only when new or raised, first-seen records when
    removed, dated later or valued higher. A file that is not in
    ``HEAD``, or a repo with no ``HEAD``, gives no warning at all: the first
    commit sets the reference. Paths are read relative to ``root``, so a
    ``root`` below the repo top works. Never raises.
    """
    findings = [*_toml_changes(root), *_baseline_changes(root)]
    return sorted(findings, key=sort_key)
