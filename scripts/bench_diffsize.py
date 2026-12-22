"""Benchmark the old snapshot diff against the storage-free diff_size.

Opt-in (``just bench-diffsize``). Builds a seeded ~2.6 GiB fixture under the
target folder, then runs each method three times and prints a table of bytes
written, elapsed time, peak scratch use and results. It refuses to run on the
device of the ``[disk_scratch]`` path in host.toml, or with less free space
than three fixtures.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import resource
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Final

from agent_practice_sprawl.diffsize import scratch_candidates

SEED: Final = 20261219
MIB: Final = 1 << 20
FIXTURE_BYTES: Final = 2600 * MIB
RUNS: Final = 3
SLACK: Final = MIB


def refuse_reason(target: Path) -> str | None:
    """Return why ``target`` must not hold the fixture, else None."""
    for shared in scratch_candidates()[:1]:
        if shared.exists() and target.stat().st_dev == shared.stat().st_dev:
            return f"{target} is on the {shared} device"
    vfs = os.statvfs(target)
    free = vfs.f_bavail * vfs.f_frsize
    if free < 3 * FIXTURE_BYTES:
        return f"{target} has {free // MIB} MiB free, needs {3 * FIXTURE_BYTES // MIB}"
    return None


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


def _tree_bytes(folder: Path) -> int:
    total = 0
    for base, _dirs, files in os.walk(folder):
        for name in files:
            try:
                total += (Path(base) / name).lstat().st_size
            except OSError:
                continue
    return total


def _git_state(repo: Path) -> str:
    digest = hashlib.sha256((repo / ".git" / "index").read_bytes())
    for path in sorted((repo / ".git" / "objects").rglob("*")):
        if path.is_file():
            digest.update(f"{path}:{path.stat().st_size}".encode())
    return digest.hexdigest()


def _evict(repo: Path) -> None:
    os.sync()
    for base, _dirs, files in os.walk(repo):
        for name in files:
            try:
                fd = os.open(Path(base) / name, os.O_RDONLY)
            except OSError:
                continue
            try:
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            finally:
                os.close(fd)


CHILD: Final = """
import json, sys, time
from pathlib import Path
from agent_practice_sprawl import diffsize, since_pass
from agent_practice_sprawl.config import parse_config
mode, root, objs = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
cfg = parse_config('')
if mode == 'old':
    tree = diffsize.snapshot_tree(root, objects=objs)
    out = None if tree is None else diffsize.diff_between(
        root, cfg, 'main', tree, diffsize.ObjectStore(objs))
elif mode == 'new':
    out = diffsize.diff_size(root, cfg, 'main')
else:
    objs.mkdir(parents=True, exist_ok=True)
    if mode != 'since_capped':
        diffsize.UNTRACKED_CAP = 4 << 30
    saved = objs / 'base.txt'
    base = saved.read_text() if saved.exists() else None
    deadline = time.monotonic() + 600
    m = since_pass.measure(root, cfg, base, objs, deadline)
    if m.snapshot is not None:
        assert since_pass.promote(root, objs, m.snapshot, deadline) is None
        saved.write_text(m.snapshot)
    out = m.note or [len(m.findings), m.snapshot is not None]
print(json.dumps(out))
"""


def run_once(mode: str, repo: Path, scratch: Path, *, cold: bool) -> dict[str, object]:
    """Run one method in a child process; return its measurements."""
    objs = scratch / ("since-state" if mode.startswith("since") else f"{mode}-objects")
    if cold:
        _evict(repo)
    before_state = _git_state(repo)
    before_git = _tree_bytes(repo / ".git")
    peak = 0
    done = threading.Event()

    def sample() -> None:
        nonlocal peak
        while not done.is_set():
            peak = max(peak, _tree_bytes(scratch))
            _ = done.wait(0.05)

    sampler = threading.Thread(target=sample)
    sampler.start()
    written_before = resource.getrusage(resource.RUSAGE_CHILDREN).ru_oublock
    start = time.monotonic()
    env = {**os.environ, "TMPDIR": str(scratch)}
    proc = subprocess.run(
        [sys.executable, "-c", CHILD, mode, str(repo), str(objs)],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    elapsed = time.monotonic() - start
    written = resource.getrusage(resource.RUSAGE_CHILDREN).ru_oublock - written_before
    done.set()
    sampler.join()
    if mode != "since_first":
        shutil.rmtree(objs, ignore_errors=True)
    result: object = json.loads(proc.stdout)
    return {
        "mode": mode,
        "cache": "cold" if cold else "warm",
        "written": written * 512,
        "seconds": elapsed,
        "peak_scratch": peak,
        "git_delta": _tree_bytes(repo / ".git") - before_git,
        "git_same": _git_state(repo) == before_state,
        "result": result,
    }


def judge(rows: list[dict[str, object]], index_size: int) -> list[str]:
    """Return the PASS criteria that failed."""
    failed: list[str] = []
    new = [r for r in rows if r["mode"] == "new"]
    old = [r for r in rows if r["mode"] == "old"]
    if len({json.dumps(r["result"]) for r in new + old}) != 1:
        failed.append("results differ between runs or methods")
    for row in new:
        written = row["written"]
        assert isinstance(written, int)
        if written > index_size + SLACK:
            failed.append(f"new wrote {written} bytes > index {index_size} + 1 MiB")
    if not all(r["git_same"] for r in rows):
        failed.append(".git/index or .git/objects changed")
    worst_new = max(float(str(r["seconds"])) for r in new)
    best_old = min(float(str(r["seconds"])) for r in old)
    if worst_new > best_old:
        failed.append("new is slower than old")
    return failed


def table(rows: list[dict[str, object]]) -> str:
    """Render the rows as a Markdown table."""
    head = "| method | run | cache | written MiB | elapsed s | peak scratch MiB | .git delta B | .git same | result |"
    lines = [head, "|" + "---|" * 9]
    for n, row in enumerate(rows):
        written, peak = int(str(row["written"])), int(str(row["peak_scratch"]))
        lines.append(
            f"| {row['mode']} | {n % RUNS + 1} | {row['cache']} | {written / MIB:.1f} "
            f"| {float(str(row['seconds'])):.2f} | {peak / MIB:.1f} | {row['git_delta']} "
            f"| {row['git_same']} | {row['result']} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Build the fixture in the target folder and print the benchmark table."""
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument(
        "target", type=Path, help="empty-or-new folder off the build scratch disk"
    )
    _ = parser.add_argument("--keep", action="store_true", help="keep the fixture")
    args = parser.parse_args(argv)
    target: Path = args.target
    target.mkdir(parents=True, exist_ok=True)
    if (reason := refuse_reason(target)) is not None:
        print(f"bench-diffsize: refusing: {reason}", file=sys.stderr)
        return 2
    work = target / "bench-diffsize"
    shutil.rmtree(work, ignore_errors=True)
    repo, scratch = work / "repo", work / "scratch"
    scratch.mkdir(parents=True)
    try:
        build_fixture(repo)
        print(f"fixture: {_tree_bytes(repo) / MIB:.0f} MiB", file=sys.stderr)
        index_size = (repo / ".git" / "index").stat().st_size
        rows = [
            run_once(mode, repo, scratch, cold=n == 0)
            for mode in ("old", "new")
            for n in range(RUNS)
        ]
        since = [
            run_once(mode, repo, scratch, cold=False)
            for mode in ("since_capped", "since_first", "since_repeat")
        ]
        print(table(rows))
        print(f"\nindex size: {index_size} bytes\n")
        print(
            "| since_pass stop | written MiB | elapsed s | peak scratch MiB | .git same | outcome |"
        )
        print("|---|---|---|---|---|---|")
        for row in since:
            print(
                f"| {row['mode']} | {int(str(row['written'])) / MIB:.1f} "
                f"| {float(str(row['seconds'])):.2f} | {int(str(row['peak_scratch'])) / MIB:.1f} "
                f"| {row['git_same']} | {row['result']} |"
            )
        failed = judge(rows, index_size)
        print("PASS" if not failed else "FAIL: " + "; ".join(failed))
        return 0 if not failed else 1
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
