"""Known advisories for a repo's lockfiles, read with ``osv-scanner`` from the farm folder.

The farm folder holds the repo's files at ``HEAD``, copied outside every repo;
``stage_lockfiles`` copies the lockfiles there. ``osv-scanner`` is not
bundled: a missing one gives ``tool-unavailable`` data, never an exception.

The scan sends the package names and versions in the staged lockfiles to
osv.dev (owner decision 41, 2026-11-24), unless portfolio.toml sets
``vulnerability_lookup = false``. ``--no-resolve`` keeps manifests from
being resolved through deps.dev, so nothing else leaves the machine. A run that
cannot reach osv.dev is reported unavailable, with that reason. library-search
still sends repo-derived text (search terms) over the network, and ``uvx`` and
``npx`` may download pinned tools on first use (pip-licenses,
license-checker-rseidelsohn, ScanCode, ast-grep, jscpd).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.portfolio.tools.farm import REGULAR_MODES, SKIPPED_GLOBS
from agent_practice_sprawl.portfolio.tools.jsonfields import str_field
from agent_practice_sprawl.portfolio.tools.repo_git import run_git
from agent_practice_sprawl.readers.tool_result import ToolResult, failed, parse_output
from agent_practice_sprawl.readers.tools import run_tool

if TYPE_CHECKING:
    from agent_practice_sprawl.portfolio.tools.repos import Repo

OSV_ENV: Final = "AGENT_PRACTICE_SPRAWL_OSV_SCANNER"
OSV_DEFAULT: Final = ("osv-scanner",)
OSV_ARGS: Final = ("scan", "source", "-r", "--no-resolve", "--format", "json")
UNREACHABLE_NOTE: Final = (
    "osv.dev could not be reached, so vulnerabilities were not checked"
)
NETWORK_MARKERS: Final = (
    "osv.dev",
    "dial tcp",
    "no such host",
    "connection refused",
    "network is unreachable",
    "i/o timeout",
    "context deadline exceeded",
    "tls handshake",
)
OSV_TIMEOUT: Final = 300.0
NO_PACKAGES: Final = 128
OSV_OK_CODES: Final = (0, 1, NO_PACKAGES)
"""0 is clean, 1 means advisories were found, 128 means no package files."""
UNPARSEABLE_OSV: Final = "osv-scanner: unparseable output"
LOCKFILES: Final = frozenset(
    {
        "uv.lock",
        "poetry.lock",
        "Pipfile.lock",
        "requirements.txt",
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "Cargo.lock",
        "go.mod",
        "Gemfile.lock",
        "composer.lock",
    }
)
"""Files ``osv-scanner`` reads; they are copied from ``HEAD`` beside the farm's source."""


@dataclass(frozen=True)
class Advisory:
    ecosystem: str
    package: str
    version: str
    ident: str
    summary: str
    source: str
    """The lockfile, relative to the repo, that names the package."""


def _source_path(entry: dict[str, object], folder: Path) -> str:
    """The lockfile's path under ``folder``; osv-scanner may print it relative to its cwd, which is ``folder``."""
    source = entry.get("source")
    raw = str_field(source, "path") if is_object(source) else ""
    full = Path(os.path.normpath(folder / raw))
    try:
        return full.relative_to(folder).as_posix()
    except ValueError:
        return PurePosixPath(raw).name


def _advisories(entry: dict[str, object], folder: Path) -> list[Advisory]:
    packages = entry.get("packages")
    if not is_list(packages):
        return []
    source = _source_path(entry, folder)
    found: list[Advisory] = []
    for item in packages:
        package = item.get("package") if is_object(item) else None
        vulns = item.get("vulnerabilities") if is_object(item) else None
        if not is_object(package) or not is_list(vulns):
            continue
        found.extend(
            Advisory(
                str_field(package, "ecosystem"),
                str_field(package, "name"),
                str_field(package, "version"),
                str_field(vuln, "id"),
                str_field(vuln, "summary"),
                source,
            )
            for vuln in vulns
            if is_object(vuln) and str_field(vuln, "id")
        )
    return found


def _parse_osv(text: str, folder: Path) -> list[Advisory]:
    """Advisories in an ``osv-scanner --format json`` report. Raises ``ValueError`` for another shape."""
    data: object = json.loads(text)
    results = data.get("results") if is_object(data) else None
    if not is_list(results):
        raise ValueError("osv-scanner output has no results")
    found = [a for r in results if is_object(r) for a in _advisories(r, folder)]
    return sorted(set(found), key=lambda a: (a.package, a.ident, a.source))


def _unreached(result: ToolResult) -> ToolResult:
    """A failed run whose error names a network problem gets the osv.dev reason added.

    Any other result, including a missing tool or a timeout, is left as it is.
    """
    if result.ok:
        return result
    lowered = result.error.lower()
    if not any(marker in lowered for marker in NETWORK_MARKERS):
        return result
    return failed(f"{result.error}; {UNREACHABLE_NOTE}")


def vulnerabilities(folder: Path) -> list[Advisory] | ToolResult:
    """Known advisories for the packages the lockfiles in the farm ``folder`` name, looked up at osv.dev.

    ``osv-scanner`` is not bundled: a missing one gives ``tool-unavailable``
    data. Exit 128 means it found no package files. Set
    ``AGENT_PRACTICE_SPRAWL_OSV_SCANNER`` to change the command.
    """
    result = run_tool(
        OSV_ENV,
        OSV_DEFAULT,
        [*OSV_ARGS, str(folder)],
        folder,
        OSV_TIMEOUT,
        ok_codes=OSV_OK_CODES,
    )
    if result.ok and result.returncode == NO_PACKAGES:
        return []
    return parse_output(
        _unreached(result), lambda text: _parse_osv(text, folder), UNPARSEABLE_OSV
    )


def stage_lockfiles(repo: Repo, folder: Path) -> list[str] | ToolResult:
    """Copy the repo's lockfiles at ``HEAD`` into ``folder``; the repo paths copied."""
    listed = run_git(("ls-tree", "-r", "-z", "HEAD"), repo.path)
    if not listed.ok:
        return listed
    staged: list[str] = []
    for entry in listed.stdout.split("\0"):
        meta, _, name = entry.partition("\t")
        fields = meta.split()
        if not fields or fields[0] not in REGULAR_MODES:
            continue
        if PurePosixPath(name).name not in LOCKFILES or matches(name, SKIPPED_GLOBS):
            continue
        shown = run_git(("show", f"HEAD:{name}"), repo.path)
        if not shown.ok:
            return shown
        target = (folder / name).resolve()
        if not target.is_relative_to(folder.resolve()):
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(shown.stdout, encoding="utf-8")
        except OSError as error:
            return failed(f"could not copy {name}: {error.strerror or error}")
        staged.append(name)
    return staged
