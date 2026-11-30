"""PreToolUse hook entry for Claude, Codex and Grok. All logic is in agent_practice_sprawl.rulesguard.hook."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "lib"))

from agent_practice_sprawl.rulesguard.hook import main

if __name__ == "__main__":
    sys.exit(main())
