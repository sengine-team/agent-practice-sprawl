"""Stand-in for an external tool in tests.

Prints the file named by FAKE_TOOL_OUTPUT. When given ``--output <dir>``, copies
FAKE_TOOL_REPORT, or else that file, to ``<dir>/jscpd-report.json`` instead. Exits with FAKE_TOOL_EXIT
(default 0). FAKE_TOOL_CAPTURE_LIST copies the ``-f`` file. FAKE_TOOL_SLEEP seconds of delay can simulate a slow tool.
FAKE_TOOL_ARGV names a file that receives the arguments as a JSON list.
"""

from __future__ import annotations

import os
import sys
import time


def main(argv: list[str]) -> int:
    delay = float(os.environ.get("FAKE_TOOL_SLEEP", "0"))
    if delay:
        time.sleep(delay)
    argv_file = os.environ.get("FAKE_TOOL_ARGV")
    if argv_file:
        import json

        with open(argv_file, "w", encoding="utf-8") as stream:
            json.dump(argv, stream)
    capture = os.environ.get("FAKE_TOOL_CAPTURE_LIST")
    if capture and "-f" in argv:
        import shutil

        shutil.copyfile(argv[argv.index("-f") + 1], capture)
    source = os.environ.get("FAKE_TOOL_OUTPUT")
    report = os.environ.get("FAKE_TOOL_REPORT") or source
    if "--output" in argv and report:
        import shutil

        out_dir = argv[argv.index("--output") + 1] or "."
        os.makedirs(out_dir, exist_ok=True)
        shutil.copyfile(report, os.path.join(out_dir, "jscpd-report.json"))
    elif source:
        with open(source, encoding="utf-8") as stream:
            sys.stdout.write(stream.read())
    message = os.environ.get("FAKE_TOOL_STDERR")
    if message:
        sys.stderr.write(message + "\n")
    return int(os.environ.get("FAKE_TOOL_EXIT", "0"))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
