"""Stand-in for an external tool in tests.

Prints the file named by FAKE_TOOL_OUTPUT. When given ``--output <dir>``, copies
FAKE_TOOL_REPORT, or else that file, to ``<dir>/jscpd-report.json`` instead. Exits with FAKE_TOOL_EXIT
(default 0). FAKE_TOOL_CAPTURE_LIST copies the ``-f`` file. FAKE_TOOL_SLEEP seconds of delay can simulate a slow tool.
FAKE_TOOL_ARGV names a file that receives the arguments as a JSON list.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path


def main(argv: list[str]) -> int:
    delay = float(os.environ.get("FAKE_TOOL_SLEEP", "0"))
    if delay:
        time.sleep(delay)
    argv_file = os.environ.get("FAKE_TOOL_ARGV")
    if argv_file:
        Path(argv_file).write_text(json.dumps(argv), encoding="utf-8")
    capture = os.environ.get("FAKE_TOOL_CAPTURE_LIST")
    if capture and "-f" in argv:
        shutil.copyfile(argv[argv.index("-f") + 1], capture)
    source = os.environ.get("FAKE_TOOL_OUTPUT")
    report = os.environ.get("FAKE_TOOL_REPORT") or source
    if "--output" in argv and report:
        out_dir = Path(argv[argv.index("--output") + 1])
        out_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(report, out_dir / "jscpd-report.json")
    elif source:
        sys.stdout.write(Path(source).read_text(encoding="utf-8"))
    message = os.environ.get("FAKE_TOOL_STDERR")
    if message:
        sys.stderr.write(message + "\n")
    return int(os.environ.get("FAKE_TOOL_EXIT", "0"))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
