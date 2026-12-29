"""Run git with one time budget shared by several calls (owner decision 50)."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final, Protocol

from agent_practice_sprawl.files import listed_files, tracked_files
from agent_practice_sprawl.lines import count_lines, module_lines, module_of

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Mapping, Sequence

    from agent_practice_sprawl.config import Config

GIT_TIMEOUT: Final = 30.0
"""Seconds for one git call that is not part of a check's shared budget."""
GIT_SECONDS: Final = 10.0
"""Seconds for all of a check's git calls about moves, well below the Stop
hook's 30 s."""
DEFAULT_BASES: Final = ("origin/HEAD", "master", "main")
INHERITED_GIT_VARS: Final = (
    "GIT_DIR",
    "GIT_COMMON_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)
"""Repository-selecting variables a git call never inherits from its caller."""


class Deadline:
    """One time budget shared by several git calls."""

    def __init__(
        self, seconds: float | None = None, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._clock: Callable[[], float] = clock
        self._end: float = clock() + (GIT_SECONDS if seconds is None else seconds)
        self.ran_out: bool = False

    def left(self) -> float:
        """Seconds left, 0 once spent; ``ran_out`` is then True."""
        left = self._end - self._clock()
        if left <= 0:
            self.ran_out = True
        return max(left, 0.0)


def _git_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in INHERITED_GIT_VARS}


def git_result(
    root: Path,
    args: Sequence[str],
    deadline: Deadline,
    *,
    extra_env: Mapping[str, str] | None = None,
    given: bytes | None = None,
) -> subprocess.CompletedProcess[bytes] | None:
    """Run git in ``root`` within ``deadline``; None when it could not finish.

    Repository-selecting variables inherited from the caller, such as
    ``GIT_DIR`` in a git hook, are dropped, so git always acts on ``root``.
    """
    seconds = deadline.left()
    if seconds <= 0:
        return None
    try:
        return subprocess.run(
            ["git", "--literal-pathspecs", *args],
            cwd=root,
            input=given,
            capture_output=True,
            check=False,
            timeout=seconds,
            env={**_git_env(), **(extra_env or {})},
        )
    except subprocess.TimeoutExpired:
        deadline.ran_out = True
        return None
    except (OSError, subprocess.SubprocessError):
        return None


def run_git(
    root: Path,
    *args: str,
    deadline: Deadline | None = None,
    extra_env: Mapping[str, str] | None = None,
    given: bytes | None = None,
) -> bytes | None:
    """Run git in ``root`` and return stdout, or None on any failure.

    ``deadline`` defaults to ``GIT_TIMEOUT`` for this call alone. ``extra_env``
    is added to git's environment; ``given`` is stdin.
    """
    budget = Deadline(GIT_TIMEOUT) if deadline is None else deadline
    done = git_result(root, args, budget, extra_env=extra_env, given=given)
    return done.stdout if done is not None and done.returncode == 0 else None


def merge_base(
    root: Path, cfg: Config | None, deadline: Deadline | None = None
) -> tuple[str, str] | None:
    """Return the base branch's name and its merge base with HEAD, or None.

    The base is ``[growth] base``, else the first of ``DEFAULT_BASES`` found.
    A gate that must not depend on that setting passes no ``cfg``.
    ``deadline`` defaults to ``GIT_TIMEOUT`` for all the candidates.
    """
    budget = Deadline(GIT_TIMEOUT) if deadline is None else deadline
    candidates = DEFAULT_BASES if cfg is None or cfg.base is None else (cfg.base,)
    for candidate in candidates:
        out = run_git(root, "merge-base", "HEAD", candidate, deadline=budget)
        sha = "" if out is None else out.decode().strip()
        if sha:
            return candidate, sha
    return None


def module_source_census(
    root: Path, cfg: Config
) -> tuple[dict[str, int], dict[str, list[str]]]:
    """Source lines and suffixes per module. Shared with the near-ceiling radar."""
    listed = listed_files(root, env=_git_env())
    files = tracked_files(root, cfg, listed=listed)
    exts: dict[str, set[str]] = {}
    for path in files:
        if suffix := PurePosixPath(path).suffix.lower():
            exts.setdefault(module_of(cfg, path), set()).add(suffix)
    counted = module_lines(cfg, count_lines(root, files))
    return counted, {name: sorted(vals) for name, vals in exts.items()}


class RadarView(Protocol):
    """Read-only fields the expiry and near-ceiling report prints."""

    @property
    def kind(self) -> str: ...
    @property
    def identity(self) -> str: ...
    @property
    def detail(self) -> str: ...
    @property
    def expires(self) -> str | None: ...
    @property
    def days_left(self) -> int | None: ...
    @property
    def lines(self) -> int | None: ...
    @property
    def ceiling(self) -> int | None: ...
    @property
    def ratio_pct(self) -> float | None: ...


type RadarRow = tuple[
    str, int | None, Sequence[RadarView], Sequence[RadarView], str | None
]


def _radar_hit(hit: RadarView) -> dict[str, object]:
    return {
        "ceiling": hit.ceiling,
        "days_left": hit.days_left,
        "detail": hit.detail,
        "expires": hit.expires,
        "identity": hit.identity,
        "kind": hit.kind,
        "lines": hit.lines,
        "ratio_pct": hit.ratio_pct,
        "severity": "warn",
    }


def format_radar(rows: Sequence[RadarRow], fmt: str) -> str:
    """Text or JSON for ``radar``. ``rows`` are root, window, expiring, near, error."""
    if fmt == "json":
        repos: list[dict[str, object]] = [
            {
                "error": error,
                "expiring": [_radar_hit(hit) for hit in soon],
                "near_ceiling": [_radar_hit(hit) for hit in near],
                "root": root,
                "window_days": window,
            }
            for root, window, soon, near, error in rows
        ]
        summary = {
            "errors": sum(row[4] is not None for row in rows),
            "expiring": sum(len(row[2]) for row in rows),
            "near_ceiling": sum(len(row[3]) for row in rows),
            "repos": len(rows),
        }
        payload: dict[str, object] = {"repos": repos, "summary": summary}
        return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    lines: list[str] = []
    expiring = near = errors = 0
    for root, window, soon, close, error in rows:
        if error is not None:
            errors += 1
            lines.append(f"{root}: error: {error}")
            continue
        shown = "off" if window is None else str(window)
        lines.append(f"{root}: window {shown}")
        lines.extend(
            f"WARN {hit.kind} {hit.identity}: {hit.detail}" for hit in (*soon, *close)
        )
        expiring += len(soon)
        near += len(close)
    lines.append(
        f"summary repos {len(rows)} expiring {expiring} near-ceiling {near} errors {errors}"
    )
    return "\n".join(lines) + "\n"


def register_radar_parser(
    radar: argparse.ArgumentParser,
    check: argparse.ArgumentParser,
    run: Callable[[argparse.Namespace], int],
) -> None:
    """Add ``--expiring-within`` to ``check`` and the options on ``radar``."""
    check.add_argument(
        "--expiring-within",
        metavar="Nd",
        help="warn inside N days and near a hard ceiling",
    )
    radar.add_argument(
        "repos", nargs="*", type=Path, help="repositories; default is --root"
    )
    radar.add_argument(
        "--root", type=Path, default=None, help="repo when no paths are given"
    )
    radar.add_argument(
        "--sidecar", type=Path, default=None, help="sidecar dir for config and state"
    )
    radar.add_argument(
        "--expiring-within", metavar="Nd", help="window; default 14d or the config"
    )
    radar.add_argument("--format", choices=("text", "json"), default="text")
    radar.set_defaults(run=run)
