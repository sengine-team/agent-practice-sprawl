"""Entry point for ``scripts/agentic-sprawl``. All logic lives in ``agentic-sprawl``."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))

from agentic_sprawl.cli import main

if __name__ == "__main__":
    sys.exit(main())
