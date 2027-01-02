# agent-practice-sprawl task runner. `just` lists the recipes; `just ci` is the full gate.
set shell := ["bash", "-euo", "pipefail", "-c"]
set dotenv-filename := ".env.just"
set positional-arguments

# List the recipes.
default:
    @just --list --unsorted

# Install the CLI and register the plugin. Arguments are passed to install.sh.
install *args:
    sh ./install.sh "$@"

# Lint Python with ruff.
lint:
    uv run ruff check scripts tests tools hooks

# Check ruff formatting.
format:
    uv run ruff format --check scripts tests tools hooks

# Lint tracked shell scripts, found by extension or shebang.
lint-sh:
    #!/bin/sh
    set -euf
    for t in shfmt shellcheck; do
        command -v "$t" >/dev/null || { echo "install $t" >&2; exit 1; }
    done
    IFS='
    '
    set -- $(git ls-files -z -- . ':!:tests/fixtures/' | xargs -0 -r shfmt -f)
    [ "$#" -gt 0 ] || { echo "lint-sh: no tracked shell scripts" >&2; exit 1; }
    shellcheck "$@"

# Check formatting of tracked shell scripts without writing.
format-check-sh:
    #!/bin/sh
    set -euf
    command -v shfmt >/dev/null || { echo "install shfmt" >&2; exit 1; }
    IFS='
    '
    set -- $(git ls-files -z -- . ':!:tests/fixtures/' | xargs -0 -r shfmt -f)
    [ "$#" -gt 0 ] || { echo "format-check-sh: no tracked shell scripts" >&2; exit 1; }
    shfmt -d "$@"

# Rewrite tracked shell scripts in place.
format-sh:
    #!/bin/sh
    set -euf
    command -v shfmt >/dev/null || { echo "install shfmt" >&2; exit 1; }
    IFS='
    '
    set -- $(git ls-files -z -- . ':!:tests/fixtures/' | xargs -0 -r shfmt -f)
    [ "$#" -gt 0 ] || { echo "format-sh: no tracked shell scripts" >&2; exit 1; }
    shfmt -w "$@"

# Typecheck the library with basedpyright.
typecheck:
    uv run basedpyright scripts

# agent-practice-builds: pytest
[doc("Run pytest in build scratch. Pass options or paths; with none it runs tests -q.")]
test *args:
    if [ "$#" -eq 0 ]; then set -- tests -q -n "${PYTEST_WORKERS:-8}"; fi; exec scripts/with-build-scratch uv run pytest "$@"

_test-files base:
    scripts/agent-practice-sprawl test-select --base "$1" --format pytest

[doc("Run pytest for changes since BASE and direct consumers. Uncertain selections run the full suite.")]
test-changed base="origin/master" *args:
    #!/usr/bin/env bash
    set -euo pipefail
    base=$1; shift
    files=()
    selection=$(scripts/agent-practice-sprawl test-select --base "$base" --format pytest --record-selection)
    if [[ "$selection" == none ]]; then
        echo 'test-changed: no test reads these changes; running the docs and Sprawl checks' >&2
        just docs
        exec just sprawl --no-update --strict
    fi
    if [[ -n "$selection" ]]; then
        mapfile -t files <<<"$selection"
    else
        files=(tests)
    fi
    exec scripts/with-build-scratch uv run pytest -q "$@" "${files[@]}"

[doc("Run the selected tests and the full suite for changes since BASE, append one agreement row to TEST_AGREEMENT_LOG, and print the counts. Fails when the full suite fails or the two disagree.")]
test-agreement base:
    #!/usr/bin/env bash
    set -euo pipefail
    base=$(git rev-parse --verify "$1^{commit}")
    log=${TEST_AGREEMENT_LOG:-${XDG_STATE_HOME:-$HOME/.local/state}/agent-practice-sprawl/test-agreement.tsv}
    mkdir -p "$(dirname "$log")"
    selection=$(just _test-files "$base")
    files=()
    if [[ -n "$selection" ]]; then mapfile -t files <<<"$selection"; fi
    run() { scripts/with-build-scratch uv run pytest -q -p no:cacheprovider "$@" >&2 && echo pass || echo fail; }
    full=$(run tests)
    selected=-; agree=-
    if [[ "$selection" == none ]]; then
        mode=none; files=()
    elif [ "${#files[@]}" -eq 0 ]; then
        mode=full
    else
        mode=selected; selected=$(run "${files[@]}")
        agree=yes; [ "$selected" = "$full" ] || agree=no
    fi
    [ -s "$log" ] || printf 'date\thead\tbase\tmode\tfiles\tselected\tfull\tagree\n' >"$log"
    row=$(printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s' "$(date -u +%FT%TZ)" "$(git rev-parse HEAD)" "$base" "$mode" "${#files[@]}" "$selected" "$full" "$agree")
    printf '%s\n' "$row" >>"$log"
    printf 'test-agreement: %s\n%s\n' "$log" "$row"
    just _agreement-summary "$log"
    [ "$agree" != no ] && [ "$full" = pass ]

# Count agreement over rows that ran selected tests; the other rows are counted apart.
_agreement-summary log:
    awk -F'\t' 'NR > 1 { rows[$4]++; if ($4 == "selected" && $8 == "yes") same++ } END { printf "agreement: %d of %d selected rows; fallback rows: %d; no-test rows: %d\n", same, rows["selected"], rows["full"], rows["none"] }' "$1"

# Run the plugin-build and install.sh checks.
plugin-tests:
    scripts/with-build-scratch bash -euo pipefail -c 'bash tests/test_build_plugin.bash; bash tests/test_install.bash'

# Build a wheel, install it into a scratch dir, and check a fixture repo.
wheel-smoke:
    scripts/with-build-scratch bash tests/wheel_smoke.bash

# Check the import-linter layer contract.
import-contract:
    uv run lint-imports --no-cache

# Check the indexed documentation.
docs:
    agent-practice-docs check --strict

# Check this repo with the checkout's own command against agent-practice-sprawl.toml. Forwards arguments, such as --strict or --format json.
sprawl *args:
    scripts/agent-practice-sprawl check "$@"

# Run deterministic or named [[perf]] budgets without updating baselines.
sprawl-perf *args:
    scripts/agent-practice-sprawl perf --no-update "$@"

# Run read-only Sprawl audit against per-language base standards and integration-point complexity.
sprawl-audit *args:
    @scripts/agent-practice-sprawl audit "$@"

# Scan test files statically for monolithic files, assertionless tests, sleep flakiness and tautologies.
test-audit *args:
    #!/bin/sh
    set -eu
    command -v audit-tests >/dev/null || { echo "install audit-tests (from agent-practice-builds)" >&2; exit 1; }
    if [ "$#" -eq 0 ]; then set -- tests; fi
    exec audit-tests "$@"

# Run lint, format, shell checks, types, the import contract, the tests, the docs and the self-check.
check: lint format lint-sh format-check-sh typecheck import-contract test plugin-tests wheel-smoke docs (sprawl "--strict") (sprawl-perf "--name" "analysis-work")

# Full local and CI gate.
ci: check

# Build the Claude and Codex plugin trees into dist/<version>.
build-plugin:
    scripts/with-build-scratch scripts/build-plugin

# Remove this project's marked runs that no build holds locked.
clean:
    @scripts/clean-build-scratch agent-practice-sprawl

# Opt-in: benchmark old vs storage-free diff_size on a seeded 2.6 GiB fixture. Pass a folder off your build scratch disk.
bench-diffsize target:
    PYTHONPATH=scripts uv run python -m diffsize_bench "$1"
