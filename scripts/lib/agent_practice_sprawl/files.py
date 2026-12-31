"""List the files agent-practice-sprawl measures."""

from __future__ import annotations

import contextlib
import glob
import re
import subprocess
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agent_practice_sprawl.config.model import Config

TEST_GLOBS: Final = (
    "tests/**",
    "**/tests/**",
    "**/test_*.py",
    "**/*_test.py",
    "**/*.test.*",
    "**/*.spec.*",
)
SOURCE_SUFFIXES: Final = frozenset(
    {
        ".c", ".cc", ".cjs", ".cpp", ".cts", ".go", ".h", ".hpp", ".java",
        ".js", ".jsx", ".mjs", ".mts", ".py", ".rb", ".rs", ".sh", ".ts", ".tsx",
    }
)  # fmt: skip


def strip_extended(name: str) -> str:
    """Drop a Windows ``\\\\?\\`` or ``//?/`` extended-length prefix if present."""
    if name.startswith(("\\\\?\\UNC\\", "//?/UNC/")):
        return "\\\\" + name[8:]
    return name[4:] if name.startswith(("\\\\?\\", "//?/")) else name


def relative_posix(name: str, root: Path) -> str:
    """Return ``name`` as a repo-relative POSIX path when it is under ``root``."""
    path = Path(strip_extended(name))
    if path.is_absolute() or path.root:
        with contextlib.suppress(ValueError):
            path = path.relative_to(Path(strip_extended(str(root))))
    return path.as_posix()


@lru_cache(maxsize=16384)
def _posix_text(value: str) -> str:
    """Normalize ``value`` the way ``PurePosixPath.full_match`` does."""
    posix = PurePosixPath(value)
    return str(posix) if posix.parts else ""


@lru_cache(maxsize=4096)
def _glob_union(patterns: tuple[str, ...]) -> re.Pattern[str]:
    """Compile pathlib globs with recursive and hidden-file matching into one regex."""
    parts = [
        glob.translate(
            _posix_text(pattern), recursive=True, include_hidden=True, seps="/"
        )
        for pattern in patterns
    ]
    return re.compile("|".join(f"(?:{part})" for part in parts))


def matches(path: str, globs: Sequence[str]) -> bool:
    """Return True when the POSIX path matches any glob."""
    if not globs:
        return False
    key = globs if isinstance(globs, tuple) else tuple(globs)
    return _glob_union(key).fullmatch(_posix_text(path)) is not None


def nested_globs(inner: Sequence[str], outer: Sequence[str]) -> bool:
    """True when each ``inner`` glob sits under a ``dir/**`` glob of ``outer``."""
    dirs = [g[:-2] for g in outer if g.endswith("/**")]
    return all(any(g != d + "**" and g.startswith(d) for d in dirs) for g in inner)


def under_docs(path: str, source: Sequence[str]) -> bool:
    """True for a top-level ``docs/`` file when no source glob starts with ``docs/``."""
    prefix = "docs/"
    return path.startswith(prefix) and not any(g.startswith(prefix) for g in source)


def is_source(path: str, cfg: Config) -> bool:
    """True when ``path`` is measured source."""
    return (
        matches(path, cfg.source)
        and not matches(path, (*cfg.tests, *cfg.generated, *cfg.vendor))
        and not under_docs(path, cfg.source)
    )


def listed_files(root: Path, *, env: Mapping[str, str] | None = None) -> list[str]:
    """List every measurable file as sorted repo-relative POSIX paths.

    These are tracked files plus untracked files that are not ignored. Listed
    files that are missing on disk are skipped. Raises ``CalledProcessError``
    when git fails.
    """
    result = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard", "-z"],
        cwd=root,
        env=env,
        check=True,
        capture_output=True,
    )
    listed = {
        raw.decode("utf-8", errors="replace")
        for raw in result.stdout.split(b"\0")
        if raw
    }
    return sorted(path for path in listed if (root / path).is_file())


def tracked_files(
    root: Path,
    cfg: Config,
    include_tests: bool = False,
    listed: Sequence[str] | None = None,
) -> list[str]:
    """List measured files as sorted repo-relative POSIX paths.

    Measured files are tracked files plus untracked files that are not ignored.
    Listed files that are missing on disk are skipped. By default the result is
    the source files; see ``is_source``. With ``include_tests`` it is only
    the test files. ``listed`` is ``listed_files(root)`` when the caller has it.
    """
    chosen: list[str] = []
    for path in listed_files(root) if listed is None else listed:
        is_test = matches(path, cfg.tests)
        if include_tests:
            if is_test:
                chosen.append(path)
        elif is_source(path, cfg):
            chosen.append(path)
    return sorted(chosen)


def left_out_notes(listed: Sequence[str], cfg: Config) -> list[str]:
    """Notes on source-glob files the generated, vendor and docs/ rules skip."""
    paths = [p for p in listed if matches(p, cfg.source) and not matches(p, cfg.tests)]
    skipped = [p for p in paths if matches(p, (*cfg.generated, *cfg.vendor))]
    docs = [p for p in paths if p not in skipped and under_docs(p, cfg.source)]
    notes: list[str] = []
    if docs:
        notes.append(
            f"{len(docs)} files under docs/ are not counted as source; "
            "add a docs/ glob to count them"
        )
    if skipped:
        notes.append(f"{len(skipped)} generated or vendored files are not counted")
    return notes
