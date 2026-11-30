---
name: performance-budgets
description: Use when refactoring for readability, when adding caching, preview or batch work, or when a repo's data folders grow.
---

# Keep request-path work measured by a budget

A cache, a preview or a batch job exists to save work, and a refactor can remove the saving
while every test stays green. A counting test shows it, and a `[[perf]]` budget makes the count
a limit that cannot rise unnoticed.

Two rules:

- Do not refactor code that runs on a request path without a `count` or `instructions` budget
  covering it.
- Do not add a cache without a test that counts the work per cache key.

## Steps for any change to cached or request-path code

Do these in order, before the refactor or the cache lands.

1. Name the expensive work: the hash, the file read, the query, the decode.
2. Write the counting test (patterns below) against the current code. It must pass before you
   change anything. This is the test that proves your change kept the saving.
3. Make the change. Rerun the test.
4. Put the test's counts in a `[[perf]]` budget of kind `count` (examples below), and seed
   the baseline once. Until `agent-practice-sprawl` is installed, the command is
   `<plugin root>/scripts/agent-practice-sprawl perf`. After `uv tool install` from a release checkout,
   the same command is `agent-practice-sprawl perf`.
5. Commit the test, the `agent-practice-sprawl.toml` entry and `.agent-practice-sprawl/baseline.json` together with the change.

A change that raises a count is a regression. Fix it, or run
`agent-practice-sprawl accept perf <identity> --reason '...'` with a reason the owner would agree with.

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
    assert all(n <= 1 for n in measure().values())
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
  expect(Object.values(counts).every((n) => n <= 1)).toBe(true);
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

## Why wall-clock time only warns

A `wall` budget reads hyperfine's mean time, which moves with machine load, thermal state and
other jobs. A fixed limit on it would fail for reasons that are not in the code, so a rise only
warns. Counts repeat exactly (0% tolerance) and instructions are near-exact (2% default tolerance), so
they fail. Use `wall` for a trend to watch, and put the limit on a count.
