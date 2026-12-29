"""Section ``arch-api-break``: public API breaks against the merge-base.

A ``full`` source; a tool that holds its condition but cannot run makes it
``tool-unavailable``, never a pass. Pins are exact; ``AGENT_PRACTICE_SPRAWL_<TOOL>``
replaces a command. Identity ``<package>::<object>: <message>``, fail when new.
The base is the merge base with the default branch: ``origin/HEAD``, else ``master`` or
``main``. ``[growth] base`` cannot move it, or a config line could switch the gate off.
With none, the gate fails and the section keeps its stored entries. A package
missing at that commit is skipped with a note and the rest still run; a listed
name that is neither a package nor a crate is unavailable.

- Python: each ``[architecture] public_packages`` entry found under a graph
  python root, ``src`` or the repo root runs ``griffe check``.
- Rust: an entry named by a ``Cargo.toml`` runs ``cargo semver-checks`` only
  when it is installed, else it is skipped quietly and its stored entries stay,
  unless ``[contracts] rust_required`` lists the crate: then it is unavailable.
  Its parser follows the documented layout and has not run against the live
  tool here.
"""

from __future__ import annotations

import posixpath
import re
import subprocess
from collections import Counter
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.files import listed_files
from agent_practice_sprawl.readers.gitcalls import merge_base
from agent_practice_sprawl.readers.tool_result import ToolResult, failed, no_report
from agent_practice_sprawl.readers.tools import Spec, installed, run_gate
from agent_practice_sprawl.records import GateOutput

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Config

API_BREAK: Final = "arch-api-break"
API_NOTE_KEY: Final = "arch-api-note"
API_NO_BASE_KEY: Final = "arch-api-no-base"
NO_BASE: Final = (
    "public packages were not compared: no merge-base with origin/HEAD, master or main"
)
GRIFFE: Final[Spec] = ("AGENT_PRACTICE_SPRAWL_GRIFFE", ("uvx", "griffe==2.4.1"))
SEMVER: Final[Spec] = (
    "AGENT_PRACTICE_SPRAWL_SEMVER_CHECKS",
    ("cargo", "semver-checks"),
)
GRIFFE_LINE: Final = re.compile(r"^(\S+):\d+: (.+?): (.+)$")
SEMVER_HEAD: Final = re.compile(r"^--- failure ([\w-]+):")


def _search_root(root: Path, cfg: Config, package: str) -> str | None:
    name = package.partition(".")[0]
    for base in (*cfg.python_roots, "src", "."):
        if (root / base / name).is_dir() or (root / base / f"{name}.py").is_file():
            return base
    return None


def _is_crate(root: Path, crate: str) -> bool:
    pattern = re.compile(rf'^name\s*=\s*"{re.escape(crate)}"', re.MULTILINE)
    return any(
        pattern.search((root / path).read_text(encoding="utf-8", errors="replace"))
        for path in listed_files(root)
        if path.endswith("Cargo.toml")
    )


def griffe_breaks(package: str, output: str) -> Counter[str]:
    """Parse ``griffe check`` lines into ``<package>::<object>: <message>``."""
    lines = (GRIFFE_LINE.match(line) for line in output.splitlines())
    return Counter(f"{package}{ID_SEP}{m[2]}: {m[3]}" for m in lines if m)


def semver_breaks(crate: str, output: str) -> Counter[str]:
    """Parse ``cargo semver-checks`` failures into ``<crate>::<lint>: <item>``."""
    found: Counter[str] = Counter()
    lint, listing = "", False
    for raw in output.splitlines():
        head, line = SEMVER_HEAD.match(raw), raw.strip()
        if head:
            lint, listing = head[1], False
        elif line == "Failed in:":
            listing = True
        elif listing and line:
            found[f"{crate}{ID_SEP}{lint}: {line.partition(', ')[0]}"] += 1
        else:
            listing = False
    return found


def _in_base(root: Path, base: str, where: str, package: str) -> bool:
    """True when the package's folder or module exists at the ``base`` commit."""
    path = posixpath.normpath(posixpath.join(where, package.partition(".")[0]))
    return any(
        subprocess.run(
            ["git", "cat-file", "-e", f"{base}:{p}"],
            cwd=root,
            capture_output=True,
            check=False,
        ).returncode
        == 0
        for p in (path, f"{path}.py")
    )


def _package_breaks(
    root: Path, cfg: Config, package: str, base: str
) -> Counter[str] | ToolResult | str:
    """Breaks for one package, or ``"new"`` / ``"absent"`` when it is not checked."""
    where = _search_root(root, cfg, package)
    parse = griffe_breaks
    if where is not None:
        if not _in_base(root, base, where, package):
            return "new"
        args = ["check", package, "--against", base, "-s", where, "--no-color"]
        done = run_gate(GRIFFE, args, root, merge=True)
    elif not _is_crate(root, package):
        return failed(f"public package {package}: not a package or a crate")
    elif not installed(SEMVER, "cargo-semver-checks"):
        if package in cfg.contracts.rust_required:
            return failed(f"rust crate {package}: cargo-semver-checks is not installed")
        return "absent"
    else:
        args = ["--baseline-rev", base, "-p", package]
        done = run_gate(SEMVER, args, root, merge=True)
        parse = semver_breaks
    if not done.ok:
        return done
    found = parse(package, done.stdout)
    return no_report(done, "api check") if done.returncode and not found else found


def api_breaks(root: Path, cfg: Config) -> GateOutput | ToolResult:
    """Return the public API breaks against the merge-base, with notes."""
    packages = cfg.architecture.public_packages
    if not packages:
        return GateOutput({API_BREAK: {}})
    base = merge_base(root, None)
    if base is None:
        return GateOutput({API_BREAK: {}}, (NO_BASE,), skip=True)
    found: Counter[str] = Counter()
    notes: list[str] = []
    carry: list[str] = []
    for package in packages:
        one = _package_breaks(root, cfg, package, base[1])
        if isinstance(one, ToolResult):
            return one
        if one == "new":
            notes.append(f"api-break skipped for {package}: new since merge-base")
        elif one == "absent":
            carry.append(f"{package}{ID_SEP}")
        elif not isinstance(one, str):
            found.update(one)
    return GateOutput({API_BREAK: dict(found)}, tuple(notes), tuple(carry))
