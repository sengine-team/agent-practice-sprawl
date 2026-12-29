"""Canonical command, project files and local hook marker."""

from __future__ import annotations

from typing import Final

APP: Final = "agent-practice-sprawl"
CONFIG: Final = "agent-practice-sprawl.toml"
APPROVAL_CONTEXT_ENV: Final = "AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT"
APPROVAL_ROOT_ENV: Final = "AGENT_PRACTICE_SPRAWL_APPROVAL_ROOT"
SIDECAR_ENV: Final = "AGENT_PRACTICE_SIDECAR"
SIDECAR_FILE: Final = "sidecar.toml"
SIDECAR_POINTER: Final = "info/agent-practice-sidecar"
NO_FILE: Final = "/dev/null"
"""What a diff header names in place of a file that is not there."""
STATE: Final = ".agent-practice-sprawl"
MARKER: Final = ".claude/agent-practice-sprawl-gate.local"
# Config files and state folders of earlier releases. The CLI refuses them and asks for a rename.
PREVIOUS_RELEASES: Final = (
    ("agentic-sprawl.toml", ".agentic-sprawl"),
    ("sprawl.toml", ".sprawl"),
    ("growth.toml", ".growth"),
)
PREVIOUS_CONFIGS: Final = tuple(config for config, _ in PREVIOUS_RELEASES)
