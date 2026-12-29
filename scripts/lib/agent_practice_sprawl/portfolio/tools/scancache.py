"""Remember what ScanCode found in each file, keyed by the file's git blob sha.

A blob sha names the exact content, so a file that did not change needs no new
scan. The cache is one JSON file in the portfolio state folder, outside every
scanned repo, written the way snapshots are: staged, made world-readable, then
renamed into place. A cache from another ScanCode version is ignored.

It also counts, per blob, the runs in which ScanCode could not read the file,
so ``supply`` can stop sending one it fails on every time.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from agent_practice_sprawl.jsonshape import is_list, is_object

CACHE_NAME: Final = "scancode-cache.json"
FILE_MODE: Final = 0o644
MAX_SCAN_ERRORS: Final = 2
"""A file ScanCode could not read in this many runs is not sent again."""


@dataclass(frozen=True)
class Seen:
    """What ScanCode found in one file's content."""

    holders: tuple[str, ...]
    licenses: tuple[str, ...]


def blob_sha(path: Path) -> str:
    """The sha git gives the file's content as a blob. Raises ``OSError`` when unreadable."""
    data = path.read_bytes()
    return hashlib.sha1(
        b"blob %d\0" % len(data) + data, usedforsecurity=False
    ).hexdigest()


def _texts(value: object) -> tuple[str, ...]:
    return tuple(v for v in value if isinstance(v, str)) if is_list(value) else ()


class ScanCache:
    """Per-blob ScanCode results; ``path`` of ``None`` keeps them in memory only."""

    def __init__(self, path: Path | None, version: str) -> None:
        self.path: Path | None = path
        self.version: str = version
        self.entries: dict[str, Seen] = {}
        self.errors: dict[str, int] = {}
        """Blob sha to the runs in which ScanCode could not read it."""
        self._load()

    def _load(self) -> None:
        if self.path is None:
            return
        try:
            data: object = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return  # no cache yet, or an unreadable one: scan afresh
        files = data.get("files") if is_object(data) else None
        if not is_object(data) or data.get("version") != self.version:
            return
        if not is_object(files):
            return
        for sha, item in files.items():
            if is_object(item):
                found = Seen(_texts(item.get("holders")), _texts(item.get("licenses")))
                self.entries[sha] = found
        errors = data.get("errors")
        for sha, count in (errors if is_object(errors) else {}).items():
            if isinstance(count, int) and not isinstance(count, bool):
                self.errors[sha] = count

    def get(self, sha: str) -> Seen | None:
        return self.entries.get(sha)

    def put(self, sha: str, seen: Seen) -> None:
        self.entries[sha] = seen
        _ = self.errors.pop(sha, None)

    def failures(self, sha: str) -> int:
        """The runs in which ScanCode could not read this blob."""
        return self.errors.get(sha, 0)

    def wanted(self, sha: str) -> bool:
        """True for a blob with no result that has not failed ``MAX_SCAN_ERRORS`` runs."""
        return self.get(sha) is None and self.failures(sha) < MAX_SCAN_ERRORS

    def fail(self, sha: str) -> None:
        """Count one more run in which ScanCode could not read this blob."""
        self.errors[sha] = self.failures(sha) + 1

    def save(self) -> None:
        """Write the cache atomically. Raises ``OSError`` when the state folder is not writable."""
        if self.path is None:
            return
        files = {
            sha: {"holders": list(s.holders), "licenses": list(s.licenses)}
            for sha, s in sorted(self.entries.items())
        }
        body = {"version": self.version, "files": files, "errors": self.errors}
        text = json.dumps(body, indent=1, sort_keys=True)
        handle, name = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        temp = Path(name)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(text + "\n")
            temp.chmod(FILE_MODE)
            temp.replace(self.path)
        finally:
            temp.unlink(missing_ok=True)
