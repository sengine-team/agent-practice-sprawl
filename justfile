# agent-practice-sprawl task runner. `just` lists the recipes; `just ci` is the full gate.
set shell := ["bash", "-euo", "pipefail", "-c"]
set dotenv-filename := ".env.just"
set positional-arguments

# List the recipes.
default:
    @just --list --unsorted

# Install the CLI with uv and copy the plugin, from a release tag or the tested commit.
install:
    sh ./install.sh

# Lint Python with ruff.
lint:
    uv run ruff check scripts tests tools hooks

# Check ruff formatting.
format:
    uv run ruff format --check scripts tests tools hooks

# Typecheck the library with basedpyright.
typecheck:
    uv run basedpyright scripts

# agent-practice-builds: pytest
[doc("Run pytest in build scratch. Pass options or paths; with none it runs tests -q.")]
test *args:
    if [ "$#" -eq 0 ]; then set -- tests -q; fi; exec scripts/with-build-scratch uv run pytest "$@"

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
agent-practice-sprawl *args:
    scripts/agent-practice-sprawl check --no-update "$@"

# Run lint, format, types, the import contract, the tests, the docs and the self-check.
check: lint format typecheck import-contract test plugin-tests wheel-smoke docs (agent-practice-sprawl "--strict")

# Full local and CI gate.
ci: check

# Build the Claude and Codex plugin trees into dist/<version>.
build-plugin:
    scripts/with-build-scratch scripts/build-plugin

# Remove this project's marked runs that no build holds locked.
clean:
    @scripts/clean-build-scratch agent-practice-sprawl
