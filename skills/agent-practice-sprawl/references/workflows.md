# Agent Practice Sprawl — Worked Workflows and Examples

On-demand worked examples for [SKILL.md](../SKILL.md).

## Split files and modules along existing boundaries

When a test file or test module hits a Sprawl line limit or budget, never drop or weaken
assertions to fit. Move intact test cases into focused files or subpackages that mirror the
source modules. Keep fixtures local to the tests that use them and share common fixtures
through the test framework's fixture mechanism or a shared test support module. If the
module total is over `budget_lines`, split the test module along those source boundaries
and review the `tests` globs that assign files to each budget.

When splitting source files to stay under `max_lines`, group related code in idiomatic
subpackages or feature directories. Avoid creating dozens of sibling files in a flat
directory. Use Python subpackages, Rust's `foo.rs` with `foo/` for its submodules,
TypeScript or JavaScript feature folders, C++ subdirectories wired through CMake,
QML modules, or shell libraries grouped under `lib/<domain>/`.

## Decide whether two folders need separate repositories

Read the change history alongside the module charters. In the placement test, both
`crypto` and `web` import `requests`, but only `crypto` is marked security-sensitive.
With 25 commits touching each folder separately and none touching both, the scanner
reports one split candidate. Review who needs to approve changes to each folder.
Separate repositories could support independent review, at the cost of coordinating
any change that crosses the boundary.

Keep the same charters and add 20 commits touching both folders. Now 20 of 70 commits
touch both, and the scanner returns no candidate. Keep the boundary inside the repo
when those joint edits need to land together. Inspect a few joint diffs before deciding:
a mechanical rename and a change to a shared interface both count as one joint commit.

## Worked example: should two repositories share their scratch scripts?

Agent Practice Builds and Agent Practice Architecture both provide
`scripts/with-build-scratch` and `scripts/clean-build-scratch`. Their test and
cleanup recipes use those commands as a pair. The Builds guide in
`docs/manual.md` tells adopters to copy both. Could one repository adopt the
other's cleaner while it still has directories created by its own wrapper?

Run this block from the Sprawl checkout with `agent-practice-architecture` and
`agent-practice-builds` checked out beside it. It exercises the scripts in
those working trees. Use Linux with Bash, POSIX sh, util-linux `flock`,
`cmp`, GNU coreutils and `/dev/fd`. The account running the example needs
a writable temporary directory on a filesystem that supports directory locks.

```sh
(
    set -eu
    for project in architecture builds; do
        for script in with-build-scratch clean-build-scratch; do
            path="../agent-practice-$project/scripts/$script"
            test -x "$path" || { echo "Missing executable: $path" >&2; exit 1; }
        done
    done
    BUILD_SCRATCH_ROOT=$(mktemp -d)
    export BUILD_SCRATCH_ROOT
    for project in architecture builds; do
        other=architecture
        if [ "$project" = architecture ]; then other=builds; fi
        prefix="agent-practice-$project"
        run=$("../$prefix/scripts/with-build-scratch" sh -c 'printf "%s\n" "$TMPDIR"')
        test -d "$run"
        "../agent-practice-$other/scripts/clean-build-scratch" "$prefix"
        test -d "$run"
        printf '%s run retained by %s cleaner\n' "$project" "$other"
        "../$prefix/scripts/clean-build-scratch" "$prefix"
        test ! -e "$run"
        printf '%s run removed by %s cleaner\n' "$project" "$project"
    done
    rmdir "$BUILD_SCRATCH_ROOT"
)
```

Each child exits before cleanup, so the run is idle. Both cleaners receive the
producer's prefix. A successful exercise prints four results and removes the
empty scratch root. If a filesystem assertion fails, the block exits nonzero.

| Directory created by | Architecture cleaner | Builds cleaner |
| --- | --- | --- |
| Architecture wrapper | Removed | Retained |
| Builds wrapper | Retained | Removed |

Architecture marks a directory with an empty `.build-scratch-run` file. Builds
writes the project name into `.build-scratch-project` and checks its contents.
All four cleanup calls exit successfully. Check whether the directory survives
to distinguish a cleanup from a skip.

Keep each pair together. That leaves two implementations to maintain, but each
checkout can reclaim its existing runs independently. A plan to share the
scripts needs a decision about who cleans directories created before the switch.
Exercise those directories with the proposed cleaner before accepting the
change. Check the lint warnings for any skipped module-budget checks. The
directory check supplies the evidence for this design choice.
