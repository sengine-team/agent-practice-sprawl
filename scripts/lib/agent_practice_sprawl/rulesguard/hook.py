"""The guard's reply to one PreToolUse event, and its stdin-to-stdout entry."""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.names import APP
from agent_practice_sprawl.rulesguard.targets import first, generated, written

if TYPE_CHECKING:
    from collections.abc import Mapping

HOST_ENV: Final = "AGENT_PRACTICE_SPRAWL_HOOK_HOST"
GROK_HOST: Final = "grok"
AGY_HOST: Final = "agy"
DIR_MODE: Final = 0o755
ERROR_LOG: Final = "hook-errors.log"


def _decode(raw: str) -> dict[str, object]:
    """The hook's JSON payload, or an empty one, as the Stop hook reads it."""
    try:
        data: object = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return {}
    return data if is_object(data) else {}


def _deny(host: str, reason: str) -> str:
    if host in (GROK_HOST, AGY_HOST):
        return json.dumps({"decision": "deny", "reason": reason})
    return json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
    )


def guard_reply(event: Mapping[str, object], host: str) -> str:
    """The hook's stdout for one PreToolUse event: a deny, or "" to allow."""
    if host == AGY_HOST and is_object(tc := event.get("toolCall")):
        tool = tc.get("name")
        tool_input = tc.get("args")
    else:
        tool = first(event, "tool_name", "toolName")
        tool_input = first(event, "tool_input", "toolInput")
    cwd = event.get("cwd")
    if not (isinstance(tool, str) and is_object(tool_input)):
        return ""
    base = Path(cwd) if isinstance(cwd, str) and cwd else Path.cwd()
    for given in written(tool, tool_input):
        rel = generated(base, given)
        if rel is not None:
            reason = (
                f"{rel} is generated from agent-practice-sprawl.toml; change the charter and "
                "run agent-practice-sprawl rules generate"
            )
            return _deny(host, reason)
    return ""


def _error_logger() -> logging.Logger:
    """A logger writing to agent-practice-sprawl's hook error log, or to stderr when it can't."""
    xdg = os.environ.get("XDG_STATE_HOME", "")
    state = (
        Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".local/state"
    )
    folder = state / APP
    handler: logging.Handler
    try:
        folder.mkdir(mode=DIR_MODE, parents=True, exist_ok=True)
        handler = logging.FileHandler(folder / ERROR_LOG, encoding="utf-8")
    except OSError:
        handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger = logging.getLogger("agent_practice_sprawl.rulesguard")
    logger.propagate = False
    logger.addHandler(handler)
    return logger


def main() -> int:
    """Read the PreToolUse event on stdin, print a deny when needed, return 0.

    A hook must never wedge the agent, so an error of its own allows the call
    and is logged with its traceback.
    """
    try:
        out = guard_reply(
            _decode(sys.stdin.buffer.read().decode(errors="replace")),
            os.getenv(HOST_ENV, "") or "unknown",
        )
    except Exception:
        logger = _error_logger()
        logger.exception("rules guard: allowed the call after an error")
        out = ""
    if out:
        _ = sys.stdout.write(out + "\n")
    return 0
