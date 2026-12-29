"""The git reads behind the raise history: one log and one batched blob read."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.names import CONFIG, PREVIOUS_CONFIGS
from agent_practice_sprawl.readers.gitcalls import Deadline, git_result

if TYPE_CHECKING:
    from pathlib import Path

MAX_CONFIG_COMMITS: Final = 200
# Read these names only from committed Git history to retain past budget raises.
NAMES: Final = (CONFIG, *PREVIOUS_CONFIGS)


@dataclass(frozen=True)
class Stop:
    """Reading ended early; ``note`` says why, or is None when there is nothing to read."""

    note: str | None


def _blobs(out: bytes, count: int) -> list[bytes | None]:
    """Split ``git cat-file --batch`` output into one blob (or None) per request."""
    blobs: list[bytes | None] = []
    pos = 0
    for _ in range(count):
        end = out.find(b"\n", pos)
        if end < 0:
            break
        line = out[pos:end]
        pos = end + 1
        parts = line.rsplit(None, 2)
        if line.endswith(b" missing") or len(parts) < 3:
            blobs.append(None)
            continue
        if not parts[2].isdigit():
            break
        size = int(parts[2])
        blobs.append(out[pos : pos + size] if parts[1] == b"blob" else None)
        pos += size + 1
    blobs.extend([None] * (count - len(blobs)))
    return blobs


def _commits(log: bytes) -> list[tuple[str, date]]:
    found: list[tuple[str, date]] = []
    for line in log.decode("utf-8", errors="replace").splitlines():
        sha, _, stamp = line.partition(" ")
        try:
            found.append((sha, date.fromisoformat(stamp)))
        except ValueError:
            continue
    return found


def prefix_of(root: Path, budget: Deadline) -> str | Stop:
    top = git_result(root, ["rev-parse", "--show-prefix"], budget)
    if top is None:
        return Stop("git is missing or ran out of time")
    head = git_result(root, ["rev-parse", "--verify", "-q", "HEAD"], budget)
    if head is None:
        return Stop("git ran out of time")
    if top.returncode != 0 or head.returncode != 0:
        return Stop(None)
    return top.stdout.decode("utf-8", errors="replace").strip()


def is_shallow(root: Path, budget: Deadline) -> bool:
    """Whether the repo is a shallow clone; False when git cannot say."""
    found = git_result(root, ["rev-parse", "--is-shallow-repository"], budget)
    return found is not None and found.stdout.strip() == b"true"


# Each config name per commit and parent, then each name at HEAD.
type Fetched = tuple[list[tuple[str, date]], list[bytes | None]]


def fetch(root: Path, budget: Deadline, prefix: str) -> Fetched | Stop:
    # --topo-order: reversed, parents come first; parallel branches are only approximated
    args = ["log", "--no-merges", "--topo-order", "--format=%H %as"]
    log = git_result(root, [*args, f"-n{MAX_CONFIG_COMMITS}", "--", *NAMES], budget)
    if log is None or log.returncode != 0:
        return Stop("git log did not finish")
    commits = _commits(log.stdout)
    paths = [prefix + name for name in NAMES]
    wanted = [f"{sha}{up}:{p}" for sha, _ in commits for up in ("", "^") for p in paths]
    wanted += [f"HEAD:{path}" for path in paths]
    given = "\n".join(wanted).encode() + b"\n"
    batch = git_result(root, ["cat-file", "--batch"], budget, given=given)
    if batch is None or batch.returncode != 0:
        return Stop("git cat-file did not finish")
    return commits, _blobs(batch.stdout, len(wanted))
