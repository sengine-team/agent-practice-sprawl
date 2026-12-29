"""The opt-in Stop hook for Claude, Codex and Grok.

The hook runs ``agent-practice-sprawl check`` when the working tree changed since its
last run. In observe mode it prints a one-line summary. In enforce mode it
blocks a stop once per tree, then lets the next stop through and logs the
failures as unresolved. It never wedges the agent: every problem becomes a
logged result and exit 0.
"""

from __future__ import annotations

import datetime
import json
import os
import sys
import time
import traceback
from dataclasses import asdict
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.config import load_config, previous_config_message
from agent_practice_sprawl.hook.repo import hook_roots, tree_hash
from agent_practice_sprawl.hook.report import (
    EXIT_OK,
    block_reason,
    parsed_findings,
    severity_counts,
    summary_text,
)
from agent_practice_sprawl.hook.running import (
    command_for,
    hook_timeout,
    run_check,
    windows_check,
)
from agent_practice_sprawl.hook.state import (
    FILE_MODE,
    HookState,
    Record,
    append_report,
    json_line,
    load_state,
    make_dir,
    save_state,
    state_base,
    state_dir,
)
from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.perf import Stop, keep_snapshot, measure_since
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.findings import Finding
HOOK_BUDGET: Final = 40.0  # The host kills the hook at 45 s.
HOST_ENV: Final = "AGENT_PRACTICE_SPRAWL_HOOK_HOST"
GROK_HOST: Final = "grok"
AGY_HOST: Final = "agy"
SHUTDOWN_REASON: Final = "shutdown"
MAX_BLOCK_ENTRIES: Final = 64

type Result = Literal["ok", "findings", "blocked", "unresolved", "timeout", "error"]


def _remember_block(state: HookState, tree: str) -> None:
    state.blocks.pop(tree, None)
    state.blocks[tree] = 1
    while len(state.blocks) > MAX_BLOCK_ENTRIES:
        del state.blocks[next(iter(state.blocks))]


def handle(event: Mapping[str, object], host: str, now: float) -> tuple[int, str]:
    """Run one Stop event. Return the exit code and the stdout JSON text."""
    deadline = time.monotonic() + HOOK_BUDGET
    if host == GROK_HOST and event.get("reason") == SHUTDOWN_REASON:
        return EXIT_OK, ""
    resolved = hook_roots(event)
    if resolved is None:
        return EXIT_OK, ""
    if isinstance(resolved, str):
        return EXIT_OK, json_line({"systemMessage": resolved})
    root, state_root = resolved
    folder = state_dir(root)
    log = folder / "reports.jsonl"
    state = load_state(folder)
    before = tree_hash(root, state_root=state_root)
    if before == state.last_tree_hash and state.blocks.get(before, 0) == 0:
        return EXIT_OK, ""
    argv, runner, run_cwd = command_for(root, state_root)
    argv = windows_check(argv)
    record: Record = {
        "timestamp": datetime.datetime.fromtimestamp(now, datetime.UTC).isoformat(),
        "host": host, "runner": runner, "tree_hash": before,
    }  # fmt: skip
    limit = hook_timeout()
    try:
        ran = run_check(argv, run_cwd, limit, approval_root=root, state_root=state_root)
    except OSError as error:
        reason = f"could not start: {error.strerror or error}"
        append_report(folder, {**record, "result": "error", "error": reason})
        message = f"agent-practice-sprawl: check failed ({runner}, {reason}). See {log}"
        return EXIT_OK, json_line({"systemMessage": message})
    if ran is None:
        append_report(folder, {**record, "result": "timeout", "counts": {}})
        message = f"agent-practice-sprawl: check timed out after {limit:g} s. See {log}"
        return EXIT_OK, json_line({"systemMessage": message})
    parsed = parsed_findings(ran)
    cfg, parsed = _config_for(state_root, parsed)
    mode = _effective_mode(cfg, parsed)
    if isinstance(parsed, str):
        append_report(folder, {**record, "result": "error", "error": parsed})
        message = f"agent-practice-sprawl: check failed ({runner}, {parsed}). See {log}"
        return EXIT_OK, json_line({"systemMessage": message})
    stop = Stop(root, folder, deadline)
    measured = measure_since(stop, cfg, state)
    parsed = [*parsed, *measured.findings]
    tree = tree_hash(root, state_root=state_root)
    result, out, logged = _decide(parsed, mode, state, tree, log)
    note = keep_snapshot(stop, state, measured, (result, parsed))
    state.last_tree_hash = tree
    save_state(folder, state)
    append_report(
        folder,
        {
            **record,
            "tree_hash": tree,
            "result": result,
            "counts": severity_counts(parsed),
            "findings": [asdict(f) for f in logged],
            **({"note": note} if note else {}),
        },
    )
    return EXIT_OK, out


def _effective_mode(cfg: Config | None, parsed: list[Finding] | str) -> str:
    if isinstance(parsed, list) and any(
        f.kind == "limit-weakening"
        and f.identity in {"growth.mode", "guardrails.max_expiry_days"}
        and f.severity == "fail"
        for f in parsed
    ):
        return "enforce"
    return cfg.mode if cfg else "observe"


def _config_for(
    root: Path, parsed: list[Finding] | str
) -> tuple[Config | None, list[Finding] | str]:
    """Load agent-practice-sprawl.toml; a bad file turns the parsed result into its error."""
    if (message := previous_config_message(root)) is not None:
        return None, parsed if isinstance(parsed, str) else message
    try:
        return load_config(root), parsed
    except ConfigError as error:
        return None, parsed if isinstance(parsed, str) else f"agent-practice-sprawl.toml: {error}"  # fmt: skip


def _decide(
    parsed: Sequence[Finding], mode: str, state: HookState, tree: str, log: Path
) -> tuple[Result, str, Sequence[Finding]]:
    """Pick the result, stdout JSON and findings to log; enforce blocks once per tree."""
    fails = [f for f in parsed if f.severity == "fail"]
    if not fails:
        state.blocks.clear()
    if mode == "enforce" and fails:
        if state.blocks.get(tree, 0) == 0:
            _remember_block(state, tree)
            reason = block_reason(parsed, log)
            return "blocked", json_line({"decision": "block", "reason": reason}), parsed
        message = f"agent-practice-sprawl: {len(fails)} fail still unresolved after one block. See {log}"
        return "unresolved", json_line({"systemMessage": message}), fails
    if parsed:
        return (
            "findings",
            json_line({"systemMessage": summary_text(parsed, log)}),
            parsed,
        )
    return "ok", "", parsed


def _decode(raw: str) -> dict[str, object]:
    try:
        data: object = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return {}
    return data if is_object(data) else {}


def _log_crash(text: str) -> Path:
    folder = state_base()
    make_dir(folder)
    path = folder / "hook-errors.log"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, FILE_MODE)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(text)
    return path


def main() -> int:
    """Read the Stop event on stdin, print the hook's JSON, return 0."""
    try:
        event = _decode(sys.stdin.read())
        host = os.getenv(HOST_ENV) or "unknown"
        code, out = handle(event, host, time.time())
        if host == AGY_HOST and out:
            parsed_out = _decode(out)
            if parsed_out.get("decision") == "block":
                out = json_line(
                    {"decision": "continue", "reason": parsed_out.get("reason", "")}
                )
            elif "systemMessage" in parsed_out:
                out = ""
    except Exception as error:  # A hook must never wedge the agent.
        stamp = datetime.datetime.now(datetime.UTC).isoformat()
        text = f"{stamp}\n{traceback.format_exc()}\n"
        try:
            where = str(_log_crash(text))
        except OSError:
            sys.stderr.write(text)
            where = "stderr"
        msg = f"agent-practice-sprawl: hook error ({type(error).__name__}); see {where}"
        code, out = EXIT_OK, json_line({"systemMessage": msg})
    if out:
        sys.stdout.write(out + "\n")
    return code
