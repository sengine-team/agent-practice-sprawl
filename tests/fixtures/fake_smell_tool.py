"""Stand-in for ruff, pydoclint or complexipy in tests.

Usage: ``fake_smell_tool.py <stdout-file|-> <report-file|-> <exit-code> [args...]``.
Prints the stdout file, copies the report file to the path after ``--output``,
records its arguments to ``FAKE_TOOL_ARGV`` when set, copies the file after ``-c`` to
``FAKE_TOOL_CONFIG`` when set, and exits with the code.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

NONE = "-"
LEADING = 3


def main(argv: list[str]) -> int:
    stdout, report, code = argv[:LEADING]
    args = argv[LEADING:]
    record = os.environ.get("FAKE_TOOL_ARGV")
    if record:
        Path(record).write_text(json.dumps(args), encoding="utf-8")
    config = os.environ.get("FAKE_TOOL_CONFIG")
    if config and "-c" in args:
        shutil.copyfile(args[args.index("-c") + 1], config)
    if stdout != NONE:
        sys.stdout.write(Path(stdout).read_text(encoding="utf-8"))
    if report != NONE and "--output" in args:
        shutil.copyfile(report, args[args.index("--output") + 1])
    return int(code)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
