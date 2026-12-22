"""The utilities module's atomic write: tempfile plus os.replace."""

import os
import tempfile
from pathlib import Path


def write_atomic(path: Path, text: str) -> None:
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as handle:
        handle.write(text)
    os.replace(handle.name, path)
