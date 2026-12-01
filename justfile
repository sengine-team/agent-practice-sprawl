# agent-practice-sprawl task runner. `just` lists the recipes; `just ci` is the full gate.
set shell := ["bash", "-euo", "pipefail", "-c"]
set dotenv-filename := ".env.just"

# List the recipes.
default:
    @just --list --unsorted

# Lint Python with ruff.
lint:
    uv run ruff check scripts tests tools hooks

# Check ruff formatting.
format:
    uv run ruff format --check scripts tests tools hooks

# Typecheck the library with basedpyright.
typecheck:
    uv run basedpyright scripts

# Run the plugin tests, then the plugin-build checks.
[script("scripts/with-build-scratch", "bash", "-euo", "pipefail")]
test:
    uv run pytest tests -q
    scripts/agent-practice-sprawl check --root . --no-update --strict
    bash tests/test_build_plugin.bash
    bash tests/test_install.bash

# Build a wheel, install it into a scratch dir, and check a fixture repo.
wheel-smoke:
    scripts/with-build-scratch bash tests/wheel_smoke.bash

# Check the import-linter layer contract.
import-contract:
    uv run lint-imports --no-cache

# Run the full gate: lint, format, types, the import contract, the tests and the wheel.
ci: lint format typecheck import-contract test wheel-smoke

# Build the Claude and Codex plugin trees into dist/<version>.
build-plugin:
    scripts/with-build-scratch scripts/build-plugin

# Check this repo against agent-practice-sprawl.toml. Forwards arguments, including --format json.
agent-practice-sprawl *ARGS:
    scripts/agent-practice-sprawl check {{ ARGS }}

# Remove this project's unlocked, marked scratch runs.
clean:
    @scripts/clean-build-scratch agent-practice-sprawl
