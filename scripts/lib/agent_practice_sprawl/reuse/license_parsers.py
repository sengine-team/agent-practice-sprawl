"""Parse each license tool's JSON into ``<ecosystem>:<package>`` to license text.

pip-licenses (``--format=json``), license-checker (``--json``) and ``uv
export`` are read here; ``cargo metadata`` is read in ``cargo_licenses``.
Each parser raises ``ValueError`` for output of another shape.
"""

from __future__ import annotations

import json
import re
from typing import Final

from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.reuse.manifests import ident

_EXPORTED: Final = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)")


def license_text(value: object) -> str:
    """One license string; a list from a tool means every license applies."""
    if isinstance(value, str):
        return value.strip().rstrip("*") or "UNKNOWN"
    if is_list(value) and value:
        return " AND ".join(license_text(item) for item in value)
    return "UNKNOWN"


def parse_pip_licenses(text: str) -> dict[str, str]:
    """``pip-licenses --format=json`` output as ``python:<package>`` to license."""
    data: object = json.loads(text)
    if not is_list(data):
        raise ValueError("not a list")
    found: dict[str, str] = {}
    for row in data:
        if is_object(row) and isinstance(row.get("Name"), str):
            found[ident("python", str(row["Name"]))] = license_text(row.get("License"))
    return found


def parse_license_checker(text: str, own: str) -> dict[str, str]:
    """``license-checker --json`` output as ``npm:<package>`` to license, minus ``own``."""
    data: object = json.loads(text)
    if not is_object(data):
        raise ValueError("not an object")
    found: dict[str, str] = {}
    for key, row in data.items():
        name = key.rsplit("@", 1)[0]
        if name and name != own and is_object(row):
            found[ident("npm", name)] = license_text(row.get("licenses"))
    return found


def parse_uv_export(text: str) -> frozenset[str]:
    """``uv export --no-header --no-annotate`` output as ``python:<package>`` ids."""
    names = (_EXPORTED.match(line) for line in text.splitlines())
    return frozenset(ident("python", found.group(1)) for found in names if found)
