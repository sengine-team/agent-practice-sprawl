# Smell catalogue decisions

These decisions describe how the catalogue measures and reports smells.

- Gap 1: cognitive complexity follows the SonarSource paper exactly; complexipy computes it for Python and eslint-plugin-sonarjs for TypeScript and JavaScript (a full source), while Rust and C++ stay in their language gates (clippy, clang-tidy).
- Gap 2: file complexity is the sum of lizard cyclomatic complexity over the file's functions, because the sum fits a threshold of 50 and lizard has no cognitive score.
- Gap 3: a smell fires when the value is greater than its threshold.
- Gap 4: nesting depth counts if, loops, switch or match and try, and the outermost control structure has depth 1.
- Gap 5: boolean operators are counted over the whole expression including parenthesised parts; `not` and ternaries are not counted.
- Gap 6: parameters count every declared parameter, including defaulted ones, *args and **kwargs, and including self, cls and this, because lizard counts them (checked with lizard 1.26.1 on a method).
- Gap 7: returns count explicit return statements in the function's own body only; yield, implicit tail values and returns in nested lambdas are not counted.
- Gap 8: duplication is not part of the catalogue; jscpd measures it, with the init default of 8 lines at 50 tokens.
- Gap 9: filter_patterns are not supported; generated and vendor globs under [growth] exempt files instead.
- Gap 10: effort per issue is not estimated; findings are counted per identity, with no minutes.
- Gap 11: issue levels are not graded; every severity starts at warn and `suggested` marks the smells meant for fail.
- Gap 12: COCOMO and technical debt ratio are not computed; the baseline ratchet replaces them.
- Gap 13: file and directory grades are not computed.
- Gap 14: lines of code use the existing line measure, unchanged by this catalogue.
- Gap 15: LCOM cohesion is not computed.
- Gap 16: cyclomatic complexity comes from lizard and feeds file-complexity and the existing cyclomatic limit.
- Gap 17: new-code-only semantics are the baseline ratchet: a smell is new when its identity count rises above the baseline, whatever lines changed.
- Gap 18: rule identifiers are the catalogue ids, and each smell reports in its own section named smell-<id>.
- Gap 19: machine output is Agent Practice Sprawl's own findings and JSON report; no tool's text table is parsed.
- Gap 20: exit status follows severity: any smell at fail that rose gives a failing exit, and warn never does.
- Gap 21: config uses one [smells.<id>] table per smell with severity and threshold; there are no per-language tables, and the checks and mode aliases are rejected. Each smell lists one source per tool in the catalogue, and (tool, rule) pairs are unique across smells.
- Gap 22: a function is any named function or method, including getters, setters and nested functions; a lambda counts only inside its enclosing function.

## Python tool pins

- ruff@0.17.6, complexipy==9.0.0 and pydoclint==0.12.0, all checked with `uvx <tool> --version`.
- ruff runs with `--select` of the rules the catalogue lists for the enabled ruff smells (BLE001, S110, ERA001, TD002, TD003; FIX001 and FIX002 are excluded; the PERF, FURB and ASYNC prefixes select every rule that starts with them, and a reported code belongs to the smell with the longest matching entry, so an exact code beats its prefix), `--isolated`, `--no-cache` and `--ignore-noqa`.
- Python version: pydoclint parses with its own interpreter, so under uv's default 3.13 it called 3.14 syntax such as `except A, B:` DOC002 and failed the source check. Its default command is now `uvx --python X.Y pydoclint==0.12.0`, where `X.Y` is the first `>=`, `~=` or `==` clause of `[project] requires-python` in the repo root's `pyproject.toml`; with none, uv picks. `AGENT_PRACTICE_SPRAWL_PYDOCLINT` still replaces the whole command. ruff 0.17.6 with `--isolated` and no `--target-version` parses 3.14 syntax, while an explicit older target such as `py313` reports it as invalid-syntax, so ruff gets no target. complexipy 9.0.0 parsed the same file. Both were checked by hand on a file with `except ValueError, TypeError:`.
- pydoclint reads an empty `[tool.pydoclint]` config so a repo's own config is never used; it prints violations on stderr, so the runner merges stderr into stdout. Only the codes the catalogue maps (DOC101 to DOC105) are counted.
- complexipy runs with `--isolated --no-ignore --ignore-complexity` and writes its JSON report to a scratch file. Each function with a cognitive score above the threshold counts 1, whatever the score.

## JavaScript and TypeScript tool pins

- eslint@10.15.0, eslint-plugin-sonarjs@4.2.2 and typescript-eslint@8.73.0 were checked with `npm view`.
- ESLint runs through `npx --yes -p <the three pins> eslint --no-config-lookup -c <temp>/eslint.config.mjs --no-inline-config -f json`. Exit 1 means findings; exit 2 is a crash and fails the source.
- The config is written from `eslint.config.template.mjs`, which has one placeholder holding a JSON object of rules. The threshold for sonarjs/cognitive-complexity comes from the catalogue after the repo's overrides (max-params and max-depth are omitted because lizard measures parameters and nesting); a smell that is `off` leaves its rule out. `no-warning-comments` is not used.
- An ES module config cannot see packages through NODE_PATH, so the template finds the npx cache's `node_modules` from the PATH entries npx adds and imports the plugins from there. The repo needs no `node_modules`.
- The config sets `basePath` to the working directory; without it ESLint matches `files` against the temp config directory and ignores every file.
- The parser is typescript-eslint's without `project`. Every rule used is untyped. A rule the catalogue lists for ESLint that the template does not know is not run, which is how a type-aware rule would be skipped.
- A fatal parse message fails the source naming the file. So does a message with no rule id and no fatal flag, such as "File ignored", because the file's smells would otherwise vanish.
- Shared helpers (the place tally, batching, type guards) moved from `smells_python.py` to `smells_common.py` so both sources use one copy.

## The ast-grep smell pack

- Layout: rules live in `ast-grep/rules/<language>/<smell>.yml` and their tests in `ast-grep/tests/`. The scan config lists `smells/ast-grep/rules`, not `smells/ast-grep`, because ast-grep loads every YAML file under a rule folder and a test file is not a rule. `ast-grep/sgconfig.yml` is the test config: run `ast-grep test --skip-snapshot-tests` in that folder.
- Rule ids are `smell-<id>-<language>`. ast-grep parses `.tsx` files with its own language, and ids must be unique, so TSX rules have `-tsx` ids, listed under the typescript source.
- Module names come from `smell-vague-name-module-<language>`: a rule limited by `files` globs to files such as `utils.py`, `utils/__init__.py`, `helpers/index.ts`, `util.rs`, `manager/mod.rs` and `helpers.cpp`, matching the file's root node. It captures no `NAME`, which tells `astgrep_smells` to count it at module scope. Rust's `mod utils;` is left to the file rule; inline `mod utils { }` is a vague name. ast-grep tests have no file path, so these rules are tested by a real scan in `test_smells_astgrep.py`.
- Returns: one match per explicit `return` (Rust `return` expressions; Bash `return` commands). `astgrep_smells` groups them by the innermost lizard function holding the line; with none, such as Bash or test files, by the enclosing function's name and start line, which the rule captures as `FN`, so two methods with one name stay apart. A function with more than the threshold is one place, at its first return.
- Boolean operators: one match per outermost `&&`/`||` (`and`/`or`) expression. Parentheses and `!`/`not` join a larger expression, and so do `[[ ]]` and `!` in Bash; anything else, such as a call or a comparison, starts a new one. A rewrite drops every operand, so the `OPS` capture holds only the operators and strings never count. Each expression over the threshold is one place. Bash `a && b || c` command lists count too.
- Hedging, narrating and changelog comments match in any letter case. Hedging no longer matches `temporary` at all (decision 16, below), so `temporary file` needs no special exclusion. The changelog branch `(changed|fixed|added|modified) (by|on)` counts only at the start of the comment; `fix bug 12` and a dated change count anywhere. Vague names match in any case, so the class `Manager` counts; module files must be lower case.
- Numbered names: `_v<digits>`, `_final` and `_fixed` always count. `_new`, `_old`, `_copy` and `_<digits>` count only when the name without the suffix is a function lizard reports in the same file, so `parse_2` beside `parse` counts but `deep_copy`, `utf_8` and `x_1` alone do not. The rule hands over that stem as the `STEM` capture. Classes are not in lizard's list, so `Report_old` beside a class `Report` is missed.
- Vague names first skipped only Python methods decorated `@override` or `@property`, and TypeScript and JavaScript getters and `override` methods. Decision 16 (below) now skips every method.
- Names are those of functions, methods, classes, structs, enums, traits, type aliases, namespaces and inline modules, and of TypeScript and JavaScript variables holding a function. Other variables are not checked.
- Suppression markers are matched in comments of their own language: `# noqa`, `# type: ignore` and `# pyright: ignore` in Python; `eslint-disable`, `@ts-ignore` and `@ts-expect-error` after `//` or `/*` in TypeScript and JavaScript; `NOLINT` after `//` or `/*` in C++; `lizard forgives` and `jscpd:ignore` in every language. Rust's `#[allow(` and `#![allow(` are attribute nodes, not comments.
- TODO without owner: a `TODO` or `FIXME` (upper case) in a comment, with no `(owner)` right after it and no link: no URL, no `#123` and no `ABC-123` key.
- Placeholders: Python stubs may keep a docstring and comments beside `pass`, `...` or `raise NotImplementedError`, which must be the body's only statement, so a dispatch fallback after `if ...: return` is not a placeholder. Bash `: "${X:=1}"` has an argument, so it is not a placeholder.
- Skipped tests: Rust is not covered, because `#[ignore]` is usually deliberate; the catalogue no longer lists Rust for this smell.
- Tests without assertion: Python accepts `assert`, any `assert*` or `_assert*` call, `raises` and `pytest.raises`, `pytest.fail` and `self.fail`, `self.check_*` and `self.verify_*` methods, and `check_*`, `verify_*`, `_check_*` or `_verify_*` functions defined in the file. TypeScript and JavaScript accept `expect*(` and `assert*` calls and `x.assert.y(` calls such as `sinon.assert.calledOnce`; helpers may be `checkRows` as well as `check_rows`. Rust accepts `assert*!` and `prop_assert*!` macros, and `#[should_panic]` tests count as checked. C++ covers `TEST`, `TEST_F` and `TEST_P`.
- Rust `#[cfg(test)]` modules are test code wherever the file is. Comment, suppression and naming rules skip them. The test-without-assertion rule captures the module's name as `TEST_MODULE`, and `astgrep_smells` then counts the test as test code.
- Commented-out code for Rust, C++ and Bash uses narrow patterns: a `//` comment ending in `;`, a lone brace or `} else {`, a commented `#include` or `#define`; in Bash a commented `NAME=value`, a lone `fi`, `done`, `esac`, `then`, `do` or `else`, or a line ending in `; then` or `; do`. Prose comments rarely look like these.
- Bash `cmd || true` is its own smell, `or-true`, suggested `warn`, so promoting swallowed-exception to `fail` leaves it alone.
- Generated and vendored files are never scanned: the `astgrep` source drops them before the one scan, so `astgrep_smells` needs no globs.
- Scan time on this repo's 796 source and test files, over five runs: 0.086 to 0.093 s with the import and surface rules, and 0.170 to 0.205 s with the smell pack added. The match count rose from 3,082 to 9,545. A later run measured 0.090 to 0.093 s against 0.195 to 0.220 s.

## Function smells from lizard

- Lizard 1.26.1 runs with `--csv -ENS`. `-ENS` ("count nested control structures") is the nesting extension's exact name. It appends a twelfth CSV column, the deepest nesting of control structures in the function; the first eleven columns and their order are unchanged. A row without it (the extension missing, or a language it does not cover) gives `nesting = None`, and deep-nesting does not fire for that function.
- Too-many-parameters and deep-nesting come from lizard for every language. ESLint `max-params` and `max-depth` are gone from the catalogue and from the ESLint source's runnable rules.
- `function_smells(funcs, cat)` returns `smell-<id>` to `{identity: count}`, like the other sources. Parameters and nesting fire when the value is greater than the threshold and count 1 per function under `<path>::<function>`, with the `#2` suffix of `function_ids` for overloads. The `PARAM` column counts `self`, `cls` and `this` (Gap 6).
- File complexity is the sum of lizard's cyclomatic complexity over a file's functions, counted 1 per file over 50 under the identity `<path>::<module>`, the same module name the other smells use for top-level code.
- A smell set to `off` gets no section. A threshold override applies. Lizard still measures generated and vendored files for the `functions` section, so the `smells-functions` source drops their identities from these smells afterwards.
- Lizard runtime over this repo's 570 tracked source files, three runs each: 0.863 to 0.872 s without `-ENS`, 0.949 to 0.967 s with it (about 10 percent more).

## Measurement, comparison and reporting

- Four producer sources: `smells-python` (fast, requires lizard), `smells-astgrep` (fast, requires astgrep and lizard), `smells-functions` (fast, requires lizard) and `smells-ts` (full, requires lizard). Lizard is required because every place is named by its enclosing function. The function smells are their own source, not part of `smells-astgrep`, so an ast-grep failure does not hide them.
- Producers own no section. Each stores its counts in `SharedInputs.smells[<name>]`; after every source has run, `measure` calls `combine_smells`, which writes every smell section under the one name `smells` in `sections_by_source`. So two sources never write one section, though several tools feed one smell (swallowed-exception, commented-out-code, todo-without-owner, cognitive-complexity).
- The combiner sums per identity. Each place counts once per smell because, for each smell, different producers read different languages; `test_smell_catalogue` checks it. Within one producer the `Tally` already counts each `(smell, path, line)` once.
- `smell-<id>` is judged only when every fast producer of that smell succeeded. If one failed, the section is left out: not judged, baseline entries kept, never read as fixed. The failed producer gives its own `tool-unavailable` warning. When a fast source that owns sections, or a smell producer, is unavailable, `init` still writes the config and every other source's baseline, names that source as not seeded, and exits 0; the first `check` that can run it seeds its sections.
- Fast and full: ESLint places go in `smell-<id>-full`, judged only in a full run where ESLint succeeded. A fast run leaves those entries alone, as it does `module-cochange`. So `smell-<id>` has the same value with or without `--full`, and ESLint never makes a fast-run section look improved or regressed.
- Severity: `section_severity` reads `[smells.<id>] severity`, then `[sections.smell-<id>] severity`, for both the plain and the `-full` section; the default is warn. `load_catalogue`, called once per run in `run_sources`, rejects the two disagreeing and unknown ids with `ConfigError`, so `check` exits 2 instead of a source failing.
- Generated and vendored files: Python and ESLint get a file list without them; the ast-grep scan already skips them; `smells-functions` drops their identities.
- Test files: Python and ESLint run over source and test files; ast-grep scans both. Lizard runs on source files only, so a place in a test file is named `<path>::<module>`, and function smells never fire in tests.
- The report: `with_fixes` appends `. Fix: <the catalogue's fix>` to each smell finding's detail, so text, JSON and the Stop hook all show it. The detail reads `N place(s) (baseline M)`.
- Moves: `measure` publishes `extra["all_ids:smells"]`, every listed source and test file as `<path>::<module>` plus every lizard function as `<path>::<name>` without its `#2` suffix. `follow_moves` treats a smell entry whose base identity is in that list as still present, for every smell section including `-full`, so it is never carried to a new identity. A rename or split that removes the old function or file still carries. The list is left out of the JSON measurement. Cost: splitting a function out of a file that keeps a same-named function reports its smells as new.
- `init` names a fast source that owns sections, or a smell producer, as not seeded when it is unavailable, and leaves its sections for the first `check` that can run it. `[sections.smell-<id>-full]` is a config error.
- Upgrade: a baseline from before smells has no smell sections; baseline seeding adds each one on the first check with one `baseline smell-<id>` warning per section, and the next check is quiet.

## Tuning four smells (decision 16)

- Hedging comment: `temporar(y|ily)` is dropped from every language's pattern, which keeps the rest of the phrase list and its case-insensitivity. The exclusion for `temporary file`, `dir` and the like had nothing left to exclude and is removed, so "temporary test trees" and "a temporary fix" no longer count.
- Placeholder: places in test files and test code no longer count. The catalogue entry sets `in_tests = false`, a new optional field read into `Smell.in_tests`; `Tally` drops a place in a test file or test module for any smell whose `in_tests` is false. Comment and naming smells get `in_tests = false` from their kind, and the field may only be set to `false` on a code or function smell, so no id is hard-coded. The Rust rule captures `TEST_MODULE` inside a `#[cfg(test)]` module, as test-without-assertion does.
- Numbered name: a `_v<digits>` name is left out when another name in the same file has the same base and another version, so `encode_challenge_v2` beside `encode_challenge_v1` or `_v4` does not count while a lone `load_v2` does. The rules hand over the base as the `VERSION_BASE` capture and `astgrep_smells` compares the enabled matches per file; a name defined twice is not a second version. A name that is only the marker, such as `_fixed`, `_v2`, `_1` or `_new`, never matches: the rule's regex needs a character other than `_` before the marker, after any `Scope::` qualifier. The stem rule for `_new`, `_old`, `_copy` and `_<digits>` stays.
- Vague name: methods are skipped, because the type gives them context. That covers Python functions defined directly in a class body, decorated or not; TypeScript and JavaScript method definitions, including object-literal methods; Rust functions in an `impl` or `trait` block; and C++ member functions defined in a class body, marked `override` or `final`, or defined outside it under a qualified name such as `Broker::handle`. A C++ free function defined as `ns::handle` is skipped too, because its qualifier looks the same. Free functions, nested local functions, classes and modules still count.
- Test without assertion is unchanged.
