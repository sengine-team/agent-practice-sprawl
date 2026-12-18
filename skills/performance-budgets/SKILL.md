---
name: performance-budgets
description: Use for performance tests of tools, daemons, collectors and scanners, or when changing caches, request paths, batch work or data folders.
---

# Keep request-path work measured by a budget

A cache, a preview or a batch job exists to save work, and a refactor can remove the saving
while every test stays green. A counting test shows it, and a `[[perf]]` budget makes the count
a limit that cannot rise unnoticed.

Two rules:

- Do not refactor code that runs on a request path without a `count` or `instructions` budget
  covering it.
- Do not add a cache without a test that counts the work per cache key.

## Gate deterministic work and memory tests in CI

For every applicable tool, daemon, collector and scanner, inventory input, scan, streaming and
retained-state paths. Add deterministic performance tests to the project test runner. Run them
through every CI path, including `just ci` where present. Document each inapplicable metric and
an applicable substitute. Never silently skip a required measurement. Demonstrate a working pilot
to the owner before adding enforcement. Record fixture seeds, tool versions, limits, commands and
evidence in the project verification skill. A missing required tool must fail clearly.

Applicable scanner and collector tests use seeded 250- and 1,000-file fixtures. Assert complete,
correct results and exact counts. Instrument the boundaries where the application looks up each
operation. Cover alternate paths, and prove each counter can observe work before trusting zero.
Count file opens, metadata stats and listings, bytes actually returned by reads, decompressions,
parses, SQLite queries, subprocess launches and network calls separately where applicable. Use
relative paths or named operations to distinguish work. Count actual bytes read, not requested
bytes. A count budget complements these assertions; it cannot replace them.

Assert cold-scan counts and a fixture-based byte bound. After warming the cache, require zero
content reads, decompressions and parses for an unchanged scan. Change one file with controlled,
distinct metadata and content. Require exactly one read and parse of that file, with no unrelated
content or archive work. Test additions, deletion and invalidation separately. Content processing
and other explicitly measured incremental work must scale with changed inputs. Metadata stats and
directory listings may still scale with all inputs. Check the results in every scenario. Inject
rereads, reparses, unrelated archive work, missing instrumentation and reset faults. The
assertions must fail when the saving disappears.

For SQLite, bound query counts per named operation. Check indexed lookup plans for identified hot
queries. Pin SQLite or use robust query-specific plan checks because plan text can change between
releases and some full scans are appropriate. Record page-cache and lookaside counters when
available. Assert operation-specific subprocess and network counts at injected boundaries.

## Bound allocations and inspect running daemons

For Python, set up fixtures in an isolated process before measurement. Collect garbage, then use
`tracemalloc` to bound peak traced allocations at both fixture scales. Exclude output consumption
or bound it explicitly. After warmup and repeated identical and changed ticks, compare the
retained traced-memory delta from the post-warmup baseline after `gc.collect()`. Also compare
cache cardinality against documented limits. Calibrate generous limits across supported
environments. Verify that full-buffer and retained-entry faults fail. `tracemalloc` does not cover
all native allocations or RSS. For native-heavy Python paths, including C, Rust and zstd
extensions, use pytest-memray or memray when supported. Verify native allocation coverage and
platform support. For Rust and C++, use suitable allocation or instruction measurements such as
DHAT and iai-callgrind or Callgrind. Lock the workload and toolchain, establish stability before
enforcement, and review dependency support and licensing before adoption.

For Linux daemons, collect controlled `/proc/PID/io` `rchar` deltas after startup and during warm
and repeated ticks. Also collect smaps RSS and isolated cgroup `memory.stat` file and anon values.
Record child-process scope, permissions, filesystem and kernel conditions. `rchar` includes cached
and unrelated reads; it is not disk bytes. These environment-dependent diagnostics do not replace
deterministic counters. Use controlled runners and calibrated limits, or report them as advisory.
Use wall-clock timing for optimization with the perf-hillclimb practice, not as a CI gate.

## Steps for any change to cached or request-path code

Do these in order, before the refactor or the cache lands.

1. Name the expensive work: the hash, the file read, the query, the decode.
2. Write the counting test (patterns below) against the current code. It must pass before you
   change anything. This is the test that proves your change kept the saving.
3. Make the change. Rerun the test.
4. Put the test's counts in a `[[perf]]` budget of kind `count` (examples below), and seed
   the baseline once. Until `agent-practice-sprawl` is installed, the command is
   `<plugin root>/scripts/agent-practice-sprawl perf`. After `sh ./install.sh` from a checkout of a release
   tag or a tested commit, the same command is `agent-practice-sprawl perf`.
5. Commit the test, the `agent-practice-sprawl.toml` entry and `.agent-practice-sprawl/baseline.json` together with the change.

A change that raises a count is a regression. Fix it, or run
`agent-practice-sprawl accept perf <identity> --reason '...'` with the reason approved by the
human owner or the workflow's [verified delegate for that decision](../agent-practice-sprawl/SKILL.md#use-the-approval-authority-supplied-by-the-session).

## Count the work per key (pytest)

Wrap the expensive function in a counter, run N requests over a few keys, and assert at most one
full computation per key. One `measure()` serves the test and the budget command:

```python
# tests/perf/thumbnail_work.py
import json
from collections import Counter
from pathlib import Path

from thumbnails import service


def measure(requests: int = 50) -> dict[str, int]:
    calls: Counter[str] = Counter()
    real = service.decode_image

    def counting(path):
        calls[Path(path).name] += 1
        return real(path)

    service.decode_image = counting
    try:
        for i in range(requests):
            service.thumbnail(f"photo-{i % 5}.jpg", width=200)
    finally:
        service.decode_image = real
    return {f"decode.{key}": n for key, n in sorted(calls.items())}


if __name__ == "__main__":
    print(json.dumps(measure()))  # last stdout line: names to integers
```

```python
# tests/perf/test_thumbnail_work.py
from thumbnail_work import measure


def test_each_image_decodes_once():
    assert measure() == {f"decode.photo-{i}.jpg": 1 for i in range(5)}
```

## Count the work per key (Vitest)

Same shape. `measure()` takes the expensive function as an argument, so it needs no `vi`.

```ts
// tests/perf/configWork.ts
type Parse = (name: string) => Promise<unknown>;

export async function measure(parseFile: Parse, load: (n: string, p: Parse) => Promise<unknown>) {
  const calls: Record<string, number> = {};
  const counting: Parse = (name) => {
    calls[`parse.${name}`] = (calls[`parse.${name}`] ?? 0) + 1;
    return parseFile(name);
  };
  for (let i = 0; i < 50; i++) await load(`site-${i % 5}.yaml`, counting);
  return calls;
}
```

```ts
// tests/perf/configWork.test.ts
import { expect, test } from "vitest";
import { measure } from "./configWork";
import { parseFile } from "../../src/disk";
import { loadConfig } from "../../src/configLoader";

test("each config file is parsed once", async () => {
  const counts = await measure(parseFile, loadConfig);
  expect(counts).toEqual(Object.fromEntries(
    Array.from({ length: 5 }, (_, i) => [`parse.site-${i}.yaml`, 1]),
  ));
});
```

```ts
// tests/perf/configWork.run.ts, run as ["npx", "tsx", "tests/perf/configWork.run.ts"]
import { measure } from "./configWork";
import { parseFile } from "../../src/disk";
import { loadConfig } from "../../src/configLoader";

measure(parseFile, loadConfig)
  .then((counts) => console.log(JSON.stringify(counts)))
  .catch((error) => {
    console.error(error);
    process.exit(1);
  });
```

The budget command is the script, not the test runner, because Vitest prints its summary
after the test's own output.

## Decide which counts to keep separate

A preview starts at three hashes and four reads. A proposed change uses five hashes
and two reads. A single operations counter reads seven on both runs. Keep separate
keys when the operations have different costs or can change independently. This
takes two counters, but the comparison identifies the extra hashing. In the perf
test, `preview.hashes` fails and its baseline stays at three. The baseline for
`preview.reads` drops to two.

For the cache examples above, start with a cold cache and five distinct inputs.
The thumbnail example uses basenames because all five files share a directory.
If the workload includes both `draft/cover.jpg` and `final/cover.jpg`, count by
relative path. Two decodes under a single `cover.jpg` key would look the same
whether the program decoded each image once or decoded only the first one twice.
Check the keys as well as their counts. An empty result can mean the workload
skipped the expensive path entirely. For a warm-cache test, populate the cache
before starting the counter and check that every request still returns its result.

## Count queries

Request-path code that loops over rows tends to issue one query per row. Cap the count:

- Django with pytest-django: `with django_assert_max_num_queries(3): client.get(url)`.
- SQLAlchemy: register a counter, then assert on it.

```python
from sqlalchemy import event

queries = []
event.listen(engine, "before_cursor_execute", lambda *a: queries.append(a[2]))
```

Print `{"queries.order_list": len(queries)}` as the last line for a `count` budget.

## Other budgets

- Allocations: run pytest-memray (Python) or dhat-rs (Rust) and print the allocation total or
  peak as a `count` value. Use `bytes` only for files on disk.
- Bundle size: `size-limit` for the shipped bundle, or a `bytes` budget on the build output
  globs.

## agent-practice-sprawl.toml entries

```toml
[[perf]]
name = "thumbnail-work"
kind = "count"
command = ["uv", "run", "python", "tests/perf/thumbnail_work.py"]
reason = "Each source image is decoded once per cache key"

[[perf]]
name = "request-path"
kind = "instructions"
command = [".venv/bin/python", "-m", "thumbnails.bench"]
reason = "Valgrind instruction count of the thumbnail request path, tolerance 2%"
```

`agent-practice-sprawl` runs `valgrind --tool=callgrind <command>` and does not follow child processes.
The command must be the process doing the work, such as a direct interpreter or a built binary,
not `uv run`. Valgrind must be installed, or the budget reports tool unavailable.

A bytes budget suits a data folder, such as a book title folder:

```toml
[[perf]]
name = "book-data"
kind = "bytes"
paths = ["data/books/**"]
reason = "Title folders hold text, notes, art and fonts; old proofs go elsewhere"
```

## What perf reports and writes

A missing tool (valgrind, hyperfine) or an unreadable path makes the budget "tool unavailable",
and `perf` exits nonzero. That is never a pass. `perf` also writes drops back to the baseline,
unless you pass `--no-update`. It prints `seeded <identity> at <value>` for each budget it
seeds, and `FAIL` or `WARN` before each finding. A `wall` value is shown in microseconds. A key
that vanishes from a `count` budget's output fails ("missing from this run"), a new key warns and
is seeded, and baseline entries of a budget removed from `agent-practice-sprawl.toml` warn and stay until you
delete them.

## Recover when one budget cannot run

Use `perf --no-update` while diagnosing a failed measurement. A plain `perf`
can tighten the baseline for a budget that completed even when another budget
made the command exit 1.

Suppose an enforce-mode repo has two seeded budgets. The `preview` count
command emits `{"hashes": 5}`, and `assets` measures eight bytes under
`assets/**`. The next run needs only three hashes, but the assets directory
is temporarily missing. The choice is whether to record the improvement now
or wait for a complete measurement.

| Command in the repository | Exit | Saved hashes | Saved bytes |
| --- | --- | --- | --- |
| `agent-practice-sprawl perf --no-update` with assets missing | 1 | 5 | 8 |
| `agent-practice-sprawl perf` with assets still missing | 1 | 3 | 8 |
| Restore the eight bytes and run `agent-practice-sprawl perf --no-update` | 0 | 3 | 8 |
| Increase the measured hashes to four and repeat the last check | 1 | 3 | 8 |

Read the rows in order. Both failed runs with missing assets report
`perf assets: tool unavailable`. The old eight-byte entry is the last
successful measurement. If the plain command already ran, inspect
`git diff -- .agent-practice-sprawl/baseline.json` before committing.
Restore the input, then rerun all budgets with `--no-update`. Keep the tighter
count if the same workload still completes in three hashes. Four hashes now
exceed that saved limit even though they fit under the original five.

## Why wall-clock time only warns

A `wall` budget reads hyperfine's mean time, which moves with machine load, thermal state and
other jobs. A fixed limit on it would fail for reasons that are not in the code, so a rise only
warns. Counts repeat exactly (0% tolerance) and instructions are near-exact (2% default tolerance), so
they fail. Use `wall` for a trend to watch, and put the limit on a count.
