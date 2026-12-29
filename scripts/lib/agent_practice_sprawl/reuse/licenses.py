"""Dependency licenses against how the repo ships (``[licenses] ship``).

``license_extra`` turns one ecosystem's inventory (``license_inventory``) into
one entry per dependency, keyed ``<ecosystem>:<package>``, judged by ``spdx``,
under ``extra["licenses:<ecosystem>"]``; a note on a partial read goes under
``extra["license-note:<ecosystem>"]`` and becomes a warning. A dependency with
no license is judged by the SPDX id in ``[licenses.overrides]`` when one is
recorded. The ``license`` finding fails for ``avoid`` and ``clean-room`` on a
dependency the repo declares directly; on a transitive one, which is installed
but not shipped, it only warns, unless ``[licenses] bundles = true`` says the
repo ships its whole environment. ``dynamic-link-only`` only warns.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.reuse.license_inventory import ecosystem_inventory
from agent_practice_sprawl.reuse.license_table import load_table
from agent_practice_sprawl.reuse.manifests import direct_dependencies, ident
from agent_practice_sprawl.reuse.spdx import judge

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from agent_practice_sprawl.config import Severity
    from agent_practice_sprawl.reuse.license_table import Judgement, LicenseTable
    from agent_practice_sprawl.reuse_config import LicensePolicy

LICENSES_PREFIX: Final = "licenses:"
"""``Measurement.extra`` keys ``licenses:<ecosystem>`` hold ``build_report``'s entries."""
NOTE_PREFIX: Final = "license-note:"
"""``Measurement.extra`` keys ``license-note:<ecosystem>`` say why fewer packages were judged."""


def _severity(judged: Judgement, *, shipped: bool) -> Literal["fail", "warn", ""]:
    if judged.verdict in {"avoid", "clean-room"} and shipped:
        return "fail"
    if judged.verdict == "avoid":
        return "warn"
    if judged.verdict in {"clean-room", "dynamic-link-only"} or judged.warn:
        return "warn"
    return ""


def build_report(
    licenses: Mapping[str, str],
    policy: LicensePolicy,
    table: LicenseTable,
    direct: frozenset[str],
) -> dict[str, dict[str, str]]:
    """One entry per dependency: its license, verdict, the table's note, severity and scope.

    ``severity`` is ``fail``, ``warn`` or empty; ``scope`` is ``direct`` or
    ``transitive``. An override in ``[licenses.overrides]`` replaces the
    license the tool printed.
    """
    overrides = {
        ident(*key.split(":", 1)): value for key, value in policy.overrides.items()
    }
    report: dict[str, dict[str, str]] = {}
    for name, printed in sorted(licenses.items()):
        override = overrides.get(name)
        expr = printed if override is None else override.license
        judged = judge(expr, policy.ship, table)
        report[name] = {
            "license": expr,
            "verdict": judged.verdict,
            "note": judged.note,
            "severity": _severity(judged, shipped=name in direct or policy.bundles),
            "scope": "direct" if name in direct else "transitive",
        }
    return report


def license_extra(
    root: Path, policy: LicensePolicy | None, ecosystem: str
) -> dict[str, object] | ToolResult:
    """``build_report`` over one ecosystem's inventory, and its note, as measurement extras.

    Empty with no policy, or when the repo has nothing of that ecosystem.
    """
    if policy is None:
        return {}
    found = ecosystem_inventory(root, ecosystem)
    if found is None or isinstance(found, ToolResult):
        return {} if found is None else found
    extra: dict[str, object] = {}
    if found.licenses:
        extra[f"{LICENSES_PREFIX}{ecosystem}"] = build_report(
            found.licenses, policy, load_table(), direct_dependencies(root)
        )
    if found.note:
        extra[f"{NOTE_PREFIX}{ecosystem}"] = found.note
    return extra


def _text(entry: dict[str, object]) -> str:
    """``<license>: <verdict> (the spec says "<note>")`` for a finding's detail.

    A transitive dependency's text ends ``, transitive``.
    """
    suffix = ", transitive" if entry.get("scope") == "transitive" else ""
    return (
        f"{entry.get('license')}: {entry.get('verdict')} "
        f'(the spec says "{entry.get("note")}"{suffix})'
    )


def _note_row(key: str, value: object) -> tuple[str, str, Severity] | None:
    """A ``license-note:<ecosystem>`` extra as a warning named for its ecosystem."""
    if not key.startswith(NOTE_PREFIX) or not isinstance(value, str):
        return None
    return (key.removeprefix(NOTE_PREFIX), value, "warn")


def _report_rows(report: Mapping[str, object]) -> list[tuple[str, str, Severity]]:
    rows: list[tuple[str, str, Severity]] = []
    for name, entry in report.items():
        if is_object(entry) and entry.get("severity") in {"fail", "warn"}:
            severity: Severity = "fail" if entry["severity"] == "fail" else "warn"
            rows.append((name, _text(entry), severity))
    return rows


def license_rows(extra: Mapping[str, object]) -> list[tuple[str, str, Severity]]:
    """``(identity, detail, severity)`` for each report entry in ``extra`` that is a finding.

    A ``license-note:<ecosystem>`` note is a warning named for its ecosystem.
    """
    rows: list[tuple[str, str, Severity]] = []
    for key, value in extra.items():
        note = _note_row(key, value)
        if note is not None:
            rows.append(note)
        elif key.startswith(LICENSES_PREFIX) and is_object(value):
            rows.extend(_report_rows(value))
    return rows


def license_hook(dependency: str, extra: Mapping[str, object]) -> str:
    """The license verdict text for a Python dependency, for a finding's detail."""
    report = extra.get(f"{LICENSES_PREFIX}python")
    if not is_object(report):
        return (
            "license verdict not checked: add a [licenses] table and run check --full"
        )
    entry = report.get(ident("python", dependency))
    if not is_object(entry):
        return (
            "license verdict unknown: no package of that name in the license inventory"
        )
    return f"license {_text(entry)}"
