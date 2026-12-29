"""Load the baseline file, and write it without losing a concurrent edit."""

from __future__ import annotations

import json
import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline.model import (
    BASELINE_PATH,
    Baseline,
    BaselineError,
    Entry,
)
from agent_practice_sprawl.baseline.parsing import (
    BOUNDARY_KEYS,
    VERSION,
    parse_baseline,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
FILE_MODE: Final = 0o644


def _entry_fields(entry: Entry) -> dict[str, int | str]:
    optional = {
        "reason": entry.reason,
        "accepted": entry.accepted,
        "expires": entry.expires,
    }
    given = {key: text for key, text in optional.items() if text is not None}
    return {"value": entry.value, **given}


def baseline_text(b: Baseline) -> str:
    """Return the sorted JSON text of ``b``, omitting empty optional fields."""
    sections = {
        name: {ident: _entry_fields(entry) for ident, entry in ids.items()}
        for name, ids in b.sections.items()
    }
    data: dict[str, object] = {
        "version": VERSION,
        "graph_rule": b.graph_rule,
        "sections": sections,
    }
    seen = {
        section: {i: {"date": s.date, "value": s.value} for i, s in ids.items()}
        for section, ids in b.first_seen.items()
        if ids
    }
    if b.boundary_rule and BOUNDARY_KEYS & set(b.sections):
        data["boundary_rule"] = b.boundary_rule
    if seen:
        data["first_seen"] = seen
    if b.identity_origin is not None:
        data["identity_origin"] = b.identity_origin
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def load_baseline(root: Path) -> Baseline:
    """Read the baseline under ``root``. A missing file is empty."""
    path = root / BASELINE_PATH
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Baseline(sections={})
    except (OSError, UnicodeDecodeError) as error:
        raise BaselineError(f"cannot read {path}: {error}") from error
    return parse_baseline(text)


def save_baseline(root: Path, b: Baseline) -> None:
    """Write the baseline atomically with mode 0644, creating ``.agent-practice-sprawl/``."""
    path = root / BASELINE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    write_baseline_bytes(
        path, baseline_text(b).replace("\n", os.linesep).encode("utf-8")
    )


@contextmanager
def _baseline_write_lock(directory: Path) -> Generator[None]:
    """Serialize Sprawl writers on POSIX without leaving a lock file behind."""
    if os.name != "posix":
        yield
        return
    import fcntl

    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def write_baseline_bytes(
    path: Path,
    content: bytes,
    *,
    expected: bytes | None = None,
    validate: Callable[[], None] | None = None,
) -> None:
    """Replace the baseline atomically, checking for edits since it was read."""
    with _baseline_write_lock(path.parent):
        if validate is not None:
            validate()
        fd, name = tempfile.mkstemp(dir=path.parent, prefix=".baseline-", suffix=".tmp")
        tmp = Path(name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
            mode = FILE_MODE
            if expected is not None:
                current = path.lstat()
                if not stat.S_ISREG(current.st_mode) or path.read_bytes() != expected:
                    raise BaselineError(
                        "baseline changed during prune; retry the preview"
                    )
                mode = stat.S_IMODE(current.st_mode)
            tmp.chmod(mode)
            tmp.replace(path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
