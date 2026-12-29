"""Build the seeded repo the benchmark measures."""

from __future__ import annotations

import random
import subprocess
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from pathlib import Path

SEED: Final = 20261219
MIB: Final = 1 << 20


def _git(root: Path, *args: str) -> None:
    _ = subprocess.run(
        ["git", "-c", "user.name=b", "-c", "user.email=b@example.invalid", *args],
        cwd=root,
        check=True,
        capture_output=True,
    )


def _random_file(path: Path, rng: random.Random, size: int, header: bytes) -> None:
    with path.open("wb") as handle:
        _ = handle.write(header)
        left = size - len(header)
        while left > 0:
            chunk = min(left, 4 * MIB)
            _ = handle.write(rng.randbytes(chunk))
            left -= chunk


def build_fixture(repo: Path) -> None:
    """Seeded fixture: 2000 committed files, 50 edits, 3 deletions, 2 GiB untracked."""
    rng = random.Random(SEED)
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    src = repo / "src"
    src.mkdir()
    for i in range(2000):
        lines = (f"line {i} {j} {rng.random():.12f}\n" for j in range(260))
        _ = (src / f"f{i:04}.txt").write_text("".join(lines), encoding="utf-8")
    for i in range(2):
        _random_file(repo / f"bin{i}.dat", rng, 100 * 1024, b"\0BIN")
    _ = (repo / ".gitignore").write_text("*.ignored\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    for i in range(43):
        with (src / f"f{i:04}.txt").open("a", encoding="utf-8") as handle:
            _ = handle.write("".join(f"edit {i} {k}\n" for k in range(10)))
    for i in range(43, 48):
        moved = src / f"f{i:04}.txt"
        target = repo / f"moved{i}.txt"
        _ = moved.rename(target)
        with target.open("a", encoding="utf-8") as handle:
            _ = handle.write("renamed and edited\n")
    for i in range(2):
        _random_file(repo / f"bin{i}.dat", rng, 100 * 1024, b"\0BIN2")
    for i in range(48, 51):
        (src / f"f{i:04}.txt").unlink()
    inputs = repo / "inputs"
    inputs.mkdir()
    png = b"\x89PNG\r\n\x1a\n"
    for i in range(190):
        _random_file(inputs / f"in{i:03}.png", rng, 10 * MIB + 800 * 1024, png)
    for i in range(10):
        text = "".join(f"t{i} {k} {rng.random()}\n" for k in range(30000))
        _ = (inputs / f"notes{i}.txt").write_text(text, encoding="utf-8")
    _random_file(repo / "huge.ignored", rng, 500 * MIB, b"")
