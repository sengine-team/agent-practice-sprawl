"""Find undeclared links: code or symlinks in one repo that reach into another by path.

A link is a ``sys.path`` entry, an ``importlib`` load from a file, or a
symlink committed at ``HEAD``. The ast-grep link rules run on the farm
folder; git commands (``ls-tree``, ``cat-file``, at ``HEAD``) only read the
scanned repo. Path expressions are read with ``pathexpr``; nothing runs.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.portfolio.reuse.helper_scan import Unavailable
from agent_practice_sprawl.portfolio.reuse.path_values import Scope
from agent_practice_sprawl.portfolio.reuse.pathexpr import expression_path, module_env
from agent_practice_sprawl.portfolio.reuse.symlinks import committed_symlinks
from agent_practice_sprawl.portfolio.tools.repos import ABSENT_OBJECT, repo_names
from agent_practice_sprawl.readers.astgrep import run_astgrep
from agent_practice_sprawl.readers.capabilities import RULES_DIR
from agent_practice_sprawl.readers.tool_result import ToolResult, failed

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agent_practice_sprawl.portfolio.tools.repos import Repo
    from agent_practice_sprawl.readers.matches import Match


LINKS_SGCONFIG: Final = RULES_DIR / "links" / "sgconfig.yml"


RULE_KINDS: Final[dict[str, Literal["sys-path", "importlib"]]] = {
    "link-sys-path": "sys-path",
    "link-importlib": "importlib",
}


type LinkKind = Literal["sys-path", "importlib", "symlink"]


@dataclass(frozen=True)
class Link:
    repo: str
    path: str
    line: int | None
    """1-based; ``None`` for a symlink."""
    kind: LinkKind
    target: str
    """The resolved absolute path."""
    into: str
    """The other repo the target lies in, by its stable name."""
    outside: bool = False
    """True when ``into`` is a git folder under the roots that is not scanned
    this week: its folder is excluded or the repo is inactive. Folders with no
    readable commits are not in the owner table, so they are not linked."""


@dataclass(frozen=True)
class Unresolved:
    """A ``sys.path`` or ``importlib`` path that could not be turned into a real location."""

    repo: str
    path: str
    line: int | None
    """1-based; ``None`` for a symlink."""
    expression: str
    """The captured path expression, or a symlink's target text."""


@dataclass(frozen=True)
class LinkScan:
    links: list[Link]
    unavailable: list[Unavailable]
    unresolved: list[Unresolved]


def _identity(path: Path) -> tuple[int, int] | None:
    """``(st_dev, st_ino)`` of an existing path, else ``None``."""
    try:
        info = path.stat()
    except (OSError, ValueError):  # ValueError: an embedded NUL byte
        return None
    return (info.st_dev, info.st_ino)


def _owner(target: Path, roots: dict[tuple[int, int], str]) -> str | None:
    """The repo whose root is ``target`` or its nearest ancestor, by device and inode.

    Comparing identities makes two paths to one folder, such as a bind mount
    or a symlinked mount point, match.
    """
    try:
        real = Path(os.path.realpath(target))
    except (OSError, ValueError):
        return None
    for candidate in (real, *real.parents):
        found = roots.get(_identity(candidate) or (-1, -1))
        if found is not None:
            return found
    return None


@dataclass(frozen=True)
class _Context:
    repo: Repo
    name: str
    roots: dict[tuple[int, int], str]
    scanned: frozenset[str]
    farm_root: Path
    envs: dict[str, dict[str, Path]]


def _env_of(ctx: _Context, path: str) -> dict[str, Path]:
    """The module-level path names of one file, read from its farm copy."""
    if path not in ctx.envs:
        try:
            text = (ctx.farm_root / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        ctx.envs[path] = module_env(text, ctx.repo.path / path)
    return ctx.envs[path]


def _code_link(match: Match, ctx: _Context) -> Link | Unresolved | None:
    """The link a ``sys.path`` or ``importlib`` match makes, ``Unresolved``, or ``None``."""
    kind = RULE_KINDS.get(match.rule)
    if kind is None:
        return None
    expression = match.captures.get("ARG", "")
    unresolved = Unresolved(ctx.name, match.path, match.line, expression)
    scope = Scope(ctx.repo.path / match.path, _env_of(ctx, match.path))
    target = expression_path(expression, scope, ctx.repo.path)
    if target is None or _identity(target) is None:
        return unresolved
    owner = _owner(target, ctx.roots)
    if owner is None or owner == ctx.name:
        return None
    real = str(Path(os.path.realpath(target)))
    outside = owner not in ctx.scanned
    return Link(ctx.name, match.path, match.line, kind, real, owner, outside)


def _symlink_links(
    ctx: _Context,
) -> tuple[list[Link], list[Unresolved], list[Unavailable]]:
    """Committed symlinks whose targets lie in another repo, and those that point nowhere."""
    repo = ctx.repo.path
    listed = committed_symlinks(repo)
    if isinstance(listed, ToolResult):
        return [], [], [Unavailable(ctx.name, "git", listed.error)]
    links: list[Link] = []
    unresolved: list[Unresolved] = []
    for path, target_text in listed:
        if target_text is None:
            unresolved.append(Unresolved(ctx.name, path, None, ABSENT_OBJECT))
            continue
        text = target_text.strip()
        target = repo / PurePosixPath(path).parent / text
        if _identity(target) is None:
            unresolved.append(Unresolved(ctx.name, path, None, text))
            continue
        owner = _owner(target, ctx.roots)
        if owner is not None and owner != ctx.name:
            real = str(Path(os.path.realpath(target)))
            outside = owner not in ctx.scanned
            links.append(Link(ctx.name, path, None, "symlink", real, owner, outside))
    return links, unresolved, []


def undeclared_links(
    repo: Repo,
    all_repos: Sequence[Repo],
    *,
    dest: Path,
    owners: Mapping[Path, str] | None = None,
) -> LinkScan:
    """Find code and symlinks in ``repo`` that reach into another repo.

    ``sys.path`` and ``importlib`` matches come from ast-grep on the repo's
    farm folder under ``dest`` (``dest`` is the folder ``build_farm``
    filled; the folder is scanned whole). Each path expression is read with ``ast``, using
    the file's module-level ``NAME = <path>`` assignments; nothing runs. A
    relative literal is relative to the repo's root; ``__file__`` expressions
    are relative to the file. A target must exist, and counts only when its
    nearest repo root, compared by device and inode, is another repo. A path
    or symlink target that cannot be read or does not exist is listed in
    ``unresolved``.

    The repo roots are ``owners`` (every git folder under the portfolio's
    roots, mapped to its repo's stable name, so a link into a clone that is
    not read, or into an excluded or inactive repo, still names its repo)
    and the paths of ``all_repos``. A link into a repo that is not in
    ``all_repos`` is marked ``outside``.
    Symlinks are the ones committed at ``HEAD``. A failed tool is named in
    ``unavailable`` and the rest still runs.
    """
    named = repo_names(all_repos)
    name = next((n for n, r in named.items() if r.path == repo.path), repo.name)
    folders = {**(owners or {}), **{r.path: n for n, r in named.items()}}
    folders[repo.path] = name
    roots = {
        ident: owner
        for path, owner in folders.items()
        if (ident := _identity(path)) is not None
    }
    scanned = frozenset({*named, name})
    ctx = _Context(repo, name, roots, scanned, dest.resolve() / name, {})
    links: list[Link] = []
    unresolved: list[Unresolved] = []
    unavailable: list[Unavailable] = []
    found = _scan_farm(ctx)
    if isinstance(found, ToolResult):
        unavailable.append(Unavailable(name, "ast-grep", found.error))
    else:
        for item in (_code_link(m, ctx) for m in found):
            if isinstance(item, Link):
                links.append(item)
            elif item is not None:
                unresolved.append(item)
    tracked, dangling, missing = _symlink_links(ctx)
    return LinkScan(links + tracked, unavailable + missing, unresolved + dangling)


def _scan_farm(ctx: _Context) -> list[Match] | ToolResult:
    """Run the link rules over the repo's whole farm folder (``.``, not every path)."""
    if not ctx.farm_root.is_dir():
        return failed("repo is not in the farm")
    return run_astgrep(ctx.farm_root, ["."], LINKS_SGCONFIG)
