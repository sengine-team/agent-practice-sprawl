"""Run the native tools on the generated rule files, for the full source ``boundaries-native``.

Each tool line that reports a broken rule becomes a ``boundary`` finding
carrying that line. A missing tool, or a failure with no line to report,
is a ``tool-unavailable`` warning for its language, never a pass.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.edgecheck.cargo import crates
from agent_practice_sprawl.edgecheck.rules import owner_of
from agent_practice_sprawl.edgecheck.rust import (
    CARGO_DEFAULT,
    CARGO_ENV,
    MODULES_DEFAULT,
    MODULES_ENV,
)
from agent_practice_sprawl.files import tracked_files
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.graph import DEPCRUISE_DEFAULT, DEPCRUISE_ENV
from agent_practice_sprawl.rulegen.charter import (
    ASK_OVERSEER,
    RULES_DIR,
    charted,
    guidance,
)
from agent_practice_sprawl.rulegen.generate import DENY_DIR, DEPCRUISE, IMPORTLINTER
from agent_practice_sprawl.rulegen.pypackages import import_roots, packages
from agent_practice_sprawl.rulegen.python import UNMATCHED, last_words, only_unmatched
from agent_practice_sprawl.rulegen.rust import MANIFEST
from agent_practice_sprawl.rulegen.typescript import TS_SUFFIXES
from agent_practice_sprawl.shscan import SHELL_SUFFIXES
from agent_practice_sprawl.tools import ToolResult, parse_output, run_tool

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config

LINT_ENV: Final = "AGENT_PRACTICE_SPRAWL_LINT_IMPORTS"
LINTER: Final = "import-linter==2.17"
UV_RUN: Final = ("uv", "run", "--quiet", "--no-project")  # --quiet: no cache progress
LINT_DEFAULT: Final = (*UV_RUN, "--with", LINTER, "lint-imports")
DENY_ENV: Final = "AGENT_PRACTICE_SPRAWL_CARGO_DENY"
DENY_PIN: Final = "aqua:EmbarkStudios/cargo-deny@0.22"
DENY_DEFAULT: Final = ("mise", "x", DENY_PIN, "--", "cargo-deny")
SHELLCHECK_ENV: Final = "AGENT_PRACTICE_SPRAWL_SHELLCHECK"
SHELLCHECK_DEFAULT: Final = ("mise", "x", "shellcheck@0.11", "--", "shellcheck")
SOURCE_CODES: Final = "--include=SC1090,SC1091,SC1094"
"""shellcheck's codes for a ``source`` it cannot follow."""
TIMEOUT: Final = 120.0
METADATA: Final = ("metadata", "--format-version", "1", "--no-deps", "--manifest-path")
METADATA_BAD: Final = "cargo metadata: unparseable output"
ANY_EXIT: Final = range(256)
HINT: Final = f"import from an allowed module or a public file, or {ASK_OVERSEER}"
RUST_WORDS: Final = ("circular dependency", "orphans in crate")


def _judge(
    cfg: Config,
    tool: tuple[str, str],
    result: ToolResult,
    pick: Callable[[str], bool],
    where: Callable[[str], str | None] = lambda _line: None,
) -> list[Finding]:
    """Findings from one ``(language, label)`` run; ``where`` names a line's module."""
    lang, label = tool
    if not result.ok:
        return [Finding("tool-unavailable", lang, f"{label}: {result.error}", "warn")]
    if result.returncode == 0:
        return []
    lines = [_clean(line) for line in result.stdout.splitlines() if pick(line)]
    if not lines:
        if only_unmatched(result.stdout):  # the edge check judges stale exceptions
            return []
        error = result.error or last_words(result.stdout, f"exit {result.returncode}")
        return [Finding("tool-unavailable", lang, f"{label}: {error}", "warn")]
    names = {m.name: m for m in cfg.modules}
    severity = cfg.section_severity.get("boundary", "warn")
    return [
        Finding(
            "boundary", f"{label}: {line}", f"{label} reports {line}; {fix}", severity
        )
        for line in dict.fromkeys(lines)
        for module in (names.get(where(line) or ""),)
        for fix in (guidance(module) if module else HINT,)
    ]


def _clean(line: str) -> str:
    return line.strip().removeprefix("-").strip()


def _run(env: str, cmd: tuple[str, ...], args: Sequence[str], root: Path) -> ToolResult:
    return run_tool(
        env, cmd, args, root, TIMEOUT, ok_codes=ANY_EXIT, stderr_to_stdout=True
    )


def _python(
    root: Path, cfg: Config, files: Sequence[str], rules_root: Path
) -> list[Finding]:
    path = (
        f"{RULES_DIR}/{IMPORTLINTER}"
        if rules_root == root
        else str(rules_root / RULES_DIR / IMPORTLINTER)
    )
    default = ("env", f"PYTHONPATH={':'.join(import_roots(files))}", *LINT_DEFAULT)
    result = _run(LINT_ENV, default, [path, "--no-cache"], root)
    pkgs = packages(files, owner_of(cfg))

    def importer(line: str) -> str | None:
        d = line.split()[0]
        found = (m for m, v in pkgs.items() for n in v if f"{d}.".startswith(f"{n}."))
        return next(found, None)

    def pick(line: str) -> bool:
        return " -> " in line and UNMATCHED not in line

    return _judge(cfg, ("python", "lint-imports"), result, pick, importer)


def _owned(
    files: Sequence[str], owner: Callable[[str], str], suffixes: frozenset[str]
) -> list[str]:
    """Files with one of ``suffixes`` in a module that is not charterless."""
    keep = (p for p in files if PurePosixPath(p).suffix in suffixes)
    return [p for p in keep if owner(p) not in CHARTERLESS_MODULES]


def _ts(
    root: Path, cfg: Config, files: Sequence[str], rules_root: Path
) -> list[Finding]:
    owner = owner_of(cfg)
    ts = _owned(files, owner, TS_SUFFIXES)
    cfg_arg = (
        f"{RULES_DIR}/{DEPCRUISE}"
        if rules_root == root
        else str(rules_root / RULES_DIR / DEPCRUISE)
    )
    args = ["--config", cfg_arg, "--output-type", "err", *ts]
    result = _run(DEPCRUISE_ENV, DEPCRUISE_DEFAULT, args, root)

    def where(line: str) -> str:
        return owner(line.split(": ", 1)[-1].split(" →")[0])

    return _judge(cfg, ("ts", "depcruise"), result, lambda line: "→" in line, where)


def _crate(root: Path, cfg: Config, manifest: str, rules_root: Path) -> list[Finding]:
    meta = run_tool(CARGO_ENV, CARGO_DEFAULT, [*METADATA, manifest], root, TIMEOUT)
    found = parse_output(meta, lambda t: crates(t, root), METADATA_BAD)
    if isinstance(found, ToolResult):
        return _judge(cfg, ("rust", "cargo metadata"), found, bool)
    findings: list[Finding] = []
    module = owner_of(cfg)(manifest)
    for crate in found:
        select = ["--manifest-path", crate.manifest, "--package", crate.name]
        select += crate.target
        deny = f"{RULES_DIR}/{DENY_DIR}/{crate.name}.toml"
        if (rules_root / deny).is_file():
            deny_arg = deny if rules_root == root else str(rules_root / deny)
            args = [*select[:2], "--config", deny_arg, "check", "bans"]
            result = _run(DENY_ENV, DENY_DEFAULT, args, root)
            tool = ("rust", "cargo deny check bans")
            findings += _judge(cfg, tool, result, _rust_line, lambda _: module)
        args = ["dependencies", "--acyclic", "--no-externs", "--no-sysroot", *select]
        result = _run(MODULES_ENV, MODULES_DEFAULT, args, root)
        label = "cargo modules dependencies --acyclic"
        findings += _judge(cfg, ("rust", label), result, _rust_line, lambda _: module)
        args = ["orphans", "--deny", *select]
        result = _run(MODULES_ENV, MODULES_DEFAULT, args, root)
        label = "cargo modules orphans --deny"
        findings += _judge(cfg, ("rust", label), result, _rust_line, lambda _: module)
    return findings


def _rust_line(line: str) -> bool:
    """A cargo-deny ban, a cargo-modules cycle or a cargo-modules orphan count."""
    return line.lstrip().startswith("error[") or any(w in line for w in RUST_WORDS)


def _shell(root: Path, cfg: Config, files: Sequence[str]) -> list[Finding]:
    owner = owner_of(cfg)
    scripts = _owned(files, owner, SHELL_SUFFIXES)
    if not scripts:
        return []
    args = ["-x", "-P", "SCRIPTDIR", "-f", "gcc", SOURCE_CODES, *scripts]
    result = _run(SHELLCHECK_ENV, SHELLCHECK_DEFAULT, args, root)

    def where(line: str) -> str:
        return owner(line.split(":")[0])

    tool = ("shell", "shellcheck -x")
    return _judge(cfg, tool, result, lambda line: "[SC" in line, where)


def native_findings(
    root: Path,
    cfg: Config,
    files: Sequence[str] | None = None,
    *,
    state_root: Path | None = None,
) -> list[Finding]:
    """Run each language's native tool on its rule file; Rust and shell need none."""
    modules = charted(cfg)
    if not modules:
        return []
    rules_root = root if state_root is None else state_root
    listed = tracked_files(root, cfg) if files is None else files
    findings: list[Finding] = []
    if (rules_root / RULES_DIR / IMPORTLINTER).is_file():
        findings += _python(root, cfg, listed, rules_root)
    if (rules_root / RULES_DIR / DEPCRUISE).is_file():
        findings += _ts(root, cfg, listed, rules_root)
    owner = owner_of(cfg)
    names = {m.name for m in modules}
    for manifest in sorted(p for p in listed if PurePosixPath(p).name == MANIFEST):
        if owner(manifest) in names:
            findings += _crate(root, cfg, manifest, rules_root)
    return findings + _shell(root, cfg, listed)
