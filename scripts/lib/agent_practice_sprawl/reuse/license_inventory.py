"""Every shipped dependency's license as an SPDX expression, read by each ecosystem's tool.

``ecosystem_inventory`` reads ``pip-licenses`` (Python), ``cargo metadata``
(Rust, only with a ``Cargo.lock``, so it never writes one) and
``license-checker-rseidelsohn`` (npm). All three read the repo and touch
nothing. Only what ships is judged:

- Python keeps the packages ``uv export --no-dev --frozen`` lists, so dev
  groups and dev extras are left out. Without a ``uv.lock``, or when ``uv
  export`` fails, it keeps the direct runtime dependencies and says so in
  ``EcosystemLicenses.note``. The repo's own package is left out.
- Rust follows only normal and build dependency edges from the workspace.
- npm runs license-checker with ``--production``.

A repo that declares runtime dependencies but has no installed environment
(no ``.venv``, no ``node_modules``, or one that holds none of them) fails, so
the check reports the license source as unavailable instead of judging
nothing. So does a repo whose dependencies sit in ``requirements*.txt``,
``setup.py`` or ``setup.cfg`` with no ``pyproject.toml`` list: it is never
passed silently. One that holds only some of them is read, with a note naming the
missing ones.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.readers.tool_result import ToolResult, failed, parse_output
from agent_practice_sprawl.readers.tools import run_tool
from agent_practice_sprawl.reuse.cargo_licenses import parse_cargo_metadata
from agent_practice_sprawl.reuse.license_parsers import (
    parse_license_checker,
    parse_pip_licenses,
    parse_uv_export,
)
from agent_practice_sprawl.reuse.manifests import (
    dev_extras,
    npm_runtime,
    own_python,
    package_name,
    python_runtime,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

PIP_LICENSES_VERSION: Final = "5.5.5"
LICENSE_CHECKER_VERSION: Final = "5.0.1"
"""The tool versions the commands pin; latest releases on PyPI and npm, checked 2026-11-24."""
TOOL_TIMEOUT: Final = 90.0
CARGO_TIMEOUT: Final = 30.0
UV_TIMEOUT: Final = 30.0
NO_ENVIRONMENT: Final = "no installed environment to read; run `{}` first"
EMPTY_ENVIRONMENT: Final = (
    "no installed environment to read: {} holds none of the {} declared "
    "dependencies; run `{}` first"
)
NO_PYPROJECT: Final = (
    "no pyproject.toml dependency list to read; "
    "licenses-python reads pyproject projects only"
)
LEGACY_MANIFESTS: Final = ("requirements*.txt", "setup.py", "setup.cfg")
MAX_NAMED: Final = 5
"""How many missing packages a note names."""


@dataclass(frozen=True)
class EcosystemLicenses:
    """One ecosystem's ``<ecosystem>:<package>`` to license, and a note on how it was read."""

    licenses: dict[str, str] = field(default_factory=dict[str, str])
    note: str = ""
    """Empty, or why fewer packages than the full runtime closure were judged."""


def _venv_python(root: Path) -> Path | None:
    for relative in (".venv/bin/python", ".venv/Scripts/python.exe"):
        if (root / relative).is_file():
            return root / relative
    return None


def _python_closure(root: Path) -> tuple[frozenset[str] | None, str]:
    """The ``python:<package>`` ids that ship, and a note when that is a fallback.

    ``None`` with no ``pyproject.toml``: nothing says what ships, so every
    installed package is judged.
    """
    if not (root / "pyproject.toml").is_file():
        return None, ""
    direct = python_runtime(root)
    if not (root / "uv.lock").is_file():
        reason = "no uv.lock"
    else:
        extras = [arg for name in dev_extras(root) for arg in ("--no-extra", name)]
        result = run_tool(
            "AGENT_PRACTICE_SPRAWL_UV",
            ("uv",),
            [
                "export",
                "--no-dev",
                "--frozen",
                "--offline",
                "--no-hashes",
                "--no-header",
                "--no-annotate",
                "--no-emit-project",
                "--all-extras",
                *extras,
            ],
            root,
            UV_TIMEOUT,
        )
        if result.ok:
            return parse_uv_export(result.stdout), ""
        reason = f"uv export failed: {result.error}"
    return direct, (
        f"python: {reason}, so only the direct runtime dependencies were judged, "
        "not what they pull in"
    )


def _installed(
    ecosystem: str, declared: frozenset[str], found: frozenset[str], where: str
) -> tuple[str, bool]:
    """A note on declared dependencies missing from ``found``, and whether all are.

    ``declared`` and ``found`` hold ``<ecosystem>:<package>`` ids.
    """
    missing = sorted(declared - found)
    if not missing:
        return "", False
    names = [name.split(":", 1)[1] for name in missing]
    shown = ", ".join(names[:MAX_NAMED]) + (", ..." if len(names) > MAX_NAMED else "")
    note = (
        f"{ecosystem}: {where} lacks {len(missing)} of {len(declared)} declared "
        f"dependencies ({shown}); their licenses were not read"
    )
    return note, len(missing) == len(declared)


def _joined(*notes: str) -> str:
    return "; ".join(note for note in notes if note)


def _legacy_python(root: Path) -> bool:
    """True when the repo declares Python dependencies outside ``pyproject.toml``."""
    return any(next(root.glob(pattern), None) for pattern in LEGACY_MANIFESTS)


def _python(root: Path) -> EcosystemLicenses | ToolResult | None:
    if not python_runtime(root) and _legacy_python(root):
        return failed(NO_PYPROJECT)
    if not (root / ".venv").is_dir():
        return (
            failed(NO_ENVIRONMENT.format("uv sync")) if python_runtime(root) else None
        )
    python = _venv_python(root)
    if python is None:
        return failed("pip-licenses: no python in .venv")
    return _read_python(root, python)


def _read_python(root: Path, python: Path) -> EcosystemLicenses | ToolResult:
    shipped, note = _python_closure(root)
    if shipped is not None and not shipped:
        return EcosystemLicenses({}, note)
    result = run_tool(
        "AGENT_PRACTICE_SPRAWL_PIP_LICENSES",
        ("uvx", f"pip-licenses=={PIP_LICENSES_VERSION}"),
        ["--format=json", "--python", str(python)],
        root,
        TOOL_TIMEOUT,
    )
    found = parse_output(result, parse_pip_licenses, "pip-licenses: unreadable output")
    if isinstance(found, ToolResult):
        return found
    own = own_python(root)
    declared = python_runtime(root) - {own}
    lacking, empty = _installed("python", declared, frozenset(found), ".venv")
    if empty:
        return failed(EMPTY_ENVIRONMENT.format(".venv", len(declared), "uv sync"))
    kept = {
        name: text
        for name, text in found.items()
        if name != own and (shipped is None or name in shipped)
    }
    return EcosystemLicenses(kept, _joined(note, lacking))


def _rust(root: Path) -> EcosystemLicenses | ToolResult | None:
    """Crates from ``cargo metadata --offline --locked``, over normal and build edges.

    Without a ``Cargo.lock`` cargo would write one, so it is not run.
    """
    if not (root / "Cargo.toml").is_file():
        return None
    if not (root / "Cargo.lock").is_file():
        return failed("cargo metadata: no Cargo.lock, and running it would write one")
    result = run_tool(
        "AGENT_PRACTICE_SPRAWL_CARGO",
        ("cargo",),
        ["metadata", "--format-version", "1", "--offline", "--locked"],
        root,
        CARGO_TIMEOUT,
    )
    found = parse_output(
        result, parse_cargo_metadata, "cargo metadata: unreadable output"
    )
    return found if isinstance(found, ToolResult) else EcosystemLicenses(found)


def _npm(root: Path) -> EcosystemLicenses | ToolResult | None:
    if not (root / "package.json").is_file():
        return None
    declared = frozenset(npm_runtime(root))
    if not (root / "node_modules").is_dir():
        return (
            failed(NO_ENVIRONMENT.format("npm ci")) if declared else EcosystemLicenses()
        )
    on_disk = frozenset(
        name
        for name in declared
        if (root / "node_modules" / name.split(":", 1)[1] / "package.json").is_file()
    )
    lacking, empty = _installed("npm", declared, on_disk, "node_modules")
    if empty:
        return failed(EMPTY_ENVIRONMENT.format("node_modules", len(declared), "npm ci"))
    own = package_name(root)
    result = run_tool(
        "AGENT_PRACTICE_SPRAWL_LICENSE_CHECKER",
        ("npx", "--yes", f"license-checker-rseidelsohn@{LICENSE_CHECKER_VERSION}"),
        ["--json", "--production"],
        root,
        TOOL_TIMEOUT,
    )
    found = parse_output(
        result,
        lambda text: parse_license_checker(text, own),
        "license-checker: unreadable output",
    )
    if isinstance(found, ToolResult):
        return found
    return EcosystemLicenses(found, lacking)


_READERS: Final[dict[str, Callable[[Path], EcosystemLicenses | ToolResult | None]]] = {
    "python": _python,
    "rust": _rust,
    "npm": _npm,
}


def ecosystem_inventory(
    root: Path, ecosystem: str
) -> EcosystemLicenses | ToolResult | None:
    """One ecosystem's shipped dependencies and their licenses, a failure, or ``None``.

    ``None`` means the repo has nothing of that ecosystem to read.
    """
    read = _READERS.get(ecosystem)
    return None if read is None else read(root)
