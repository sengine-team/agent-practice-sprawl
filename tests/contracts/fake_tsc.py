"""Stand-in for ``tsc`` in tests: copies ``<package>/types`` into ``--outDir``.

The package's committed ``types`` folder plays the emitted declarations, so
the merge-base worktree and HEAD each emit what they hold. FAKE_TSC_EXIT sets
the exit code (default 0). ``--showConfig`` names ``types`` as the
``rootDir``, so ``dist/index.d.ts`` maps to ``types/index.d.ts``.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    package = Path(argv[argv.index("-p") + 1])
    if "--showConfig" in argv:
        sys.stdout.write('{"compilerOptions": {"rootDir": "types"}}')
        return 0
    out = Path(argv[argv.index("--outDir") + 1])
    code = int(os.environ.get("FAKE_TSC_EXIT", "0"))
    if code == 0 and (package / "types").is_dir():
        shutil.copytree(package / "types", out, dirs_exist_ok=True)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
