"""Parses and resolves ``enforced_by`` ids in decision records.

``section:``, ``rule:`` and ``test:`` ids are looked up; ``lint:`` and
``manual:`` ids resolve on form alone, which ``adrlint`` already checks.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

__all__ = ["IdIndex", "is_manual", "resolves", "rule_ids"]

RULE_ID: Final = re.compile(r"^id:\s*['\"]?([\w.-]+)", re.MULTILINE)
MANUAL: Final = "manual:"


class IdIndex(NamedTuple):
    """What ids resolve against: section names, rule ids and listed files."""

    sections: frozenset[str]
    rules: frozenset[str]
    files: frozenset[str]


def rule_ids(root: Path, rule_dirs: Sequence[str]) -> frozenset[str]:
    """Every ``id:`` in the YAML rule files under ``rule_dirs``."""
    found: set[str] = set()
    for folder in rule_dirs:
        base = root / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.y*ml")):
            try:
                found.update(RULE_ID.findall(path.read_text(encoding="utf-8")))
            except (OSError, UnicodeDecodeError):
                continue
    return frozenset(found)


def _test_resolves(root: Path, files: frozenset[str], target: str) -> bool:
    path, _, name = target.partition("::")
    if path not in files:
        return False
    if not name:
        return True
    try:
        text = (root / path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    pattern = rf"^\s*(?:async\s+)?def {re.escape(name)}\b"
    return re.search(pattern, text, re.MULTILINE) is not None


def resolves(ident: str, root: Path, index: IdIndex) -> bool:
    """Whether ``ident`` names a section, rule or test that exists."""
    kind, _, value = ident.partition(":")
    if kind == "section":
        return value in index.sections
    if kind == "rule":
        return value in index.rules
    if kind == "test":
        return _test_resolves(root, index.files, value)
    return kind in {"lint", "manual"} and bool(value)


def is_manual(ident: str) -> bool:
    """Whether ``ident`` rests on review alone."""
    return ident.startswith(MANUAL)
