# Purpose rules

Each rule matches a whole function that does one common job by hand. A match
starts on the function's `def` line (`function` in TypeScript, `fn` in Rust).
The weekly portfolio scan reads these rules, and so does `agent-practice-sprawl check`
for the `reimplementation` section. Rule ids are `purpose-<purpose>`, with a
`-ts` or `-rust` suffix for those languages. Python has every purpose.

| Purpose | Python rule matches | Use instead |
| --- | --- | --- |
| `atomic-write` | a rename or replace into place after a write; `$P.replace` counts only when `$P` came from `tempfile` or `.with_suffix(...)` in the same function, so `str.replace` never matches. Also `-ts` and `-rust`. | `tempfile.NamedTemporaryFile` plus `os.replace`, from the utilities module |
| `json-io` | `json.load`, `loads`, `dump` or `dumps` with `open(...)` or a `Path` read or write in the same function (`Image.open` does not count, and `check` leaves out a function that only does `json.loads(path.read_text())` in one expression). Also `-ts`. | `json.loads(path.read_text())` where the file is read, or a JSON helper in the utilities module |
| `file-hash` | a `hashlib` digest fed from a file: a read passed to the hash or to `update`, or `update` in a loop over reads. `hashlib.file_digest` itself does not count, and no match counts in a file that must run on a Python before 3.11, by the type checker's `executionEnvironments` or `requires-python`. Also `-ts`. | `hashlib.file_digest` |
| `backoff` | a loop that sleeps for a delay it grows in the same loop (`*= 2`, `min(delay * 2, ...)`, `sleep(2 ** n)`) | a retry helper in the utilities module, or the `tenacity` package |
| `argv-parse` | reading `sys.argv` and comparing it with `--option` strings; a function using `argparse`, `click` or `typer` is skipped | `argparse` |
| `path-contain` | `".." in` a plain string (`".." in path.parts` does not count), or `startswith` on a resolved path or on a name bound to one in the same function | `Path.resolve()` with `Path.is_relative_to` |
| `codec` | the base64 alphabet, `%02x` formatting inside a loop or `join`, or `int(s[i:j], 16)` over slices (one `%02x` value, such as a colour, is skipped) | `base64` and `bytes.hex` / `bytes.fromhex` |
| `toml-yaml-parse` | a loop that splits `key = value` or `key: value` lines and skips `#` comments | `tomllib`, or a YAML library |
| `date-parse` | splitting a date string on `-` or matching `\d{4}-\d{2}` and turning the pieces into `int` | `datetime.date.fromisoformat` or `datetime.datetime.strptime` |

TypeScript uses `node:fs` and `node:crypto` calls; Rust has `atomic-write`
(`fs::write` or `File::create` with `fs::rename`).

A match counts only in a function of at most 25 lines, as lizard measures it.
Helpers are small; a large function that also reads JSON does something else.

Utilities, vendored, generated and test files never count: name the utilities
in `agent-practice-sprawl.toml` with `[reuse] utilities = ["src/util/**"]`. A known
reimplementation is accepted with `agent-practice-sprawl accept reimplementation <id>`.
