"""Copy each repo's committed config files into the scan folder."""

from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.files import matches
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.portfolio.tools.farm import REGULAR_MODES, SKIPPED_GLOBS
from agent_practice_sprawl.portfolio.tools.repo_git import run_git
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.portfolio.run_state import PortfolioRun
    from agent_practice_sprawl.portfolio.tools.repos import Repo
TSCONFIG: Final = "tsconfig*.json"
"""TypeScript configs copied into the farm, so the import graph can resolve imports."""


def head_agent_practice_sprawl_toml(path: Path) -> str | ToolResult | None:
    """The text of ``agent-practice-sprawl.toml`` at ``HEAD``.

    ``None`` when the file is missing, or a ToolResult if Git fails.
    """
    names = (
        "ls-tree",
        "-z",
        "--name-only",
        "HEAD",
        "--",
        CONFIG,
    )
    listed = run_git(names, path)
    if not listed.ok:
        return listed
    if CONFIG not in listed.stdout.split("\0"):
        return None
    shown = run_git(("show", f"HEAD:{CONFIG}"), path)
    return shown.stdout if shown.ok else shown


def write_head_configs(run: PortfolioRun, name: str, repo: Repo) -> Config | None:
    """The repo's ``agent-practice-sprawl.toml`` at ``HEAD``, copied into its farm folder.

    ``None`` when HEAD has none, or when it cannot be read or parsed; those
    two are recorded as unavailable.
    """
    text = head_agent_practice_sprawl_toml(repo.path)
    if text is None:
        return None
    if isinstance(text, ToolResult):
        run.missing(name, "git", text.error, "package_candidates", "splits")
        return None
    try:
        cfg = parse_config(text)
    except ConfigError as error:
        run.missing(name, CONFIG, str(error), "package_candidates", "splits")
        return None
    if run.in_farm(name):
        (run.farm_dir / name / CONFIG).write_text(text, encoding="utf-8")
        _copy_tsconfigs(run, name, repo)
    return cfg


def head_tsconfigs(path: Path) -> dict[str, str] | ToolResult:
    """Each regular ``tsconfig*.json`` at ``HEAD``, by path, outside vendored folders."""
    listed = run_git(("ls-tree", "-r", "-z", "HEAD"), path)
    if not listed.ok:
        return listed
    texts: dict[str, str] = {}
    for entry in listed.stdout.split("\0"):
        meta, _, name = entry.partition("\t")
        fields = meta.split()
        if not fields or fields[0] not in REGULAR_MODES:
            continue
        if not fnmatchcase(PurePosixPath(name).name, TSCONFIG):
            continue
        if matches(name, SKIPPED_GLOBS):
            continue
        shown = run_git(("show", f"HEAD:{name}"), path)
        if not shown.ok:
            return shown
        texts[name] = shown.stdout
    return texts


def _copy_tsconfigs(run: PortfolioRun, name: str, repo: Repo) -> None:
    """Copy the repo's ``tsconfig*.json`` files at ``HEAD`` into its farm folder."""
    texts = head_tsconfigs(repo.path)
    if isinstance(texts, ToolResult):
        run.missing(name, "git", texts.error, "package_candidates")
        return
    for path, text in texts.items():
        target = run.farm_dir / name / path
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        except OSError as error:
            reason = f"could not copy {path}: {error.strerror or error}"
            run.missing(name, "farm", reason, "package_candidates")
