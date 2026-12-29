"""The opt-in Stop hook for Claude, Codex and Grok.

The hook runs ``agent-practice-sprawl check`` when the working tree changed since its
last run. In observe mode it prints a one-line summary. In enforce mode it
blocks a stop once per tree, then lets the next stop through and logs the
failures as unresolved. It never wedges the agent: every problem becomes a
logged result and exit 0.
"""

from __future__ import annotations

import contextlib
import datetime
import hashlib
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.commands import common
from agent_practice_sprawl.commands.report import render_text
from agent_practice_sprawl.config import (
    ConfigError,
    load_config,
    previous_config_message,
    resolve_target,
)
from agent_practice_sprawl.diffsize import scratch_dir, unwind_on_sigterm
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.names import (
    APP,
    APPROVAL_CONTEXT_ENV,
    APPROVAL_ROOT_ENV,
    CONFIG,
    MARKER,
    STATE,
)
from agent_practice_sprawl.perf_since import Stop, keep_snapshot, measure_since
from agent_practice_sprawl.ratchet import Finding
from agent_practice_sprawl.root import SHIM

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agent_practice_sprawl.config import Config, Severity

REFUSAL: Final = "agent-practice-sprawl: refusing tracked opt-in marker"
TIME_CAP: Final = 30.0
HOOK_BUDGET: Final = 40.0  # The host kills the hook at 45 s.
TIMEOUT_ENV: Final = "AGENT_PRACTICE_SPRAWL_HOOK_TIMEOUT"
HOST_ENV: Final = "AGENT_PRACTICE_SPRAWL_HOOK_HOST"
GROK_HOST: Final = "grok"
AGY_HOST: Final = "agy"
SHUTDOWN_REASON: Final = "shutdown"
SUMMARY_TIMEOUT: Final = 5.0
REAP_TIMEOUT: Final = 2.0
MAX_BLOCK_ENTRIES: Final = 64
MAX_SUMMARY_CHANGES: Final = 10
JUSTFILES: Final = ("justfile", "Justfile", ".justfile")
DIR_MODE: Final = 0o755
FILE_MODE: Final = 0o644
EXIT_OK: Final = 0
EXIT_REGRESSION: Final = 1

type Result = Literal["ok", "findings", "blocked", "unresolved", "timeout", "error"]
type Record = dict[str, object]


def _json(data: Mapping[str, object]) -> str:
    return json.dumps(data, ensure_ascii=False)


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, check=False
    )


def repo_root(cwd: Path) -> Path | None:
    """Return the top of the git work tree holding ``cwd``, or None outside one."""
    try:
        done = _git(cwd, "rev-parse", "--show-toplevel")
    except OSError:
        return None
    if done.returncode != 0:
        return None
    top = os.fsdecode(done.stdout).strip()
    return Path(top) if top else None


def _xdg_state() -> Path:
    """Return ``$XDG_STATE_HOME``, defaulting to ``~/.local/state``."""
    xdg = os.environ.get("XDG_STATE_HOME", "")
    return (
        Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".local/state"
    )


def _state_base() -> Path:
    """Return ``$XDG_STATE_HOME/agent-practice-sprawl``."""
    return _xdg_state() / APP


def state_dir(root: Path) -> Path:
    """Return ``<state base>/<repo-name>-<sha1(root)[:8]>`` for the repo at ``root``."""
    resolved = root.resolve()
    digest = hashlib.sha1(str(resolved).encode(), usedforsecurity=False).hexdigest()
    name = f"{resolved.name}-{digest[:8]}"
    return _state_base() / name


def _tracked(root: Path, rel: str) -> bool:
    return bool(_git(root, "ls-files", "-z", "--", rel).stdout)


def tree_hash(root: Path, *, state_root: Path | None = None) -> str:
    """Hash approval context, git status, the diff and untracked, unignored files."""
    digest = hashlib.sha256()
    digest.update(common.approval_context_for(root, state_root).encode())
    digest.update(b"\0")
    for args in (("status", "--porcelain=v1", "-z"), ("diff", "--binary", "HEAD")):
        done = _git(root, *args)
        digest.update(f"{' '.join(args)}\0{done.returncode}\0".encode())
        digest.update(done.stdout)
    untracked = _git(root, "ls-files", "-o", "--exclude-standard", "-z").stdout
    for raw in sorted(p for p in untracked.split(b"\0") if p):
        digest.update(b"file\0" + raw + b"\0")
        path = root / os.fsdecode(raw)
        try:
            content = path.read_bytes()
        except OSError as error:
            content = f"<unreadable: {type(error).__name__}>".encode()
        digest.update(f"{len(content)}\0".encode() + content)
    if state_root is not None and state_root.resolve() != root.resolve():
        for rel in (CONFIG, f"{STATE}/baseline.json"):
            target = state_root / rel
            data = target.read_bytes() if target.is_file() else b""
            digest.update(f"sidecar\0{rel}\0{len(data)}\0".encode() + data)
    return digest.hexdigest()


@dataclass
class _State:
    last_tree_hash: str | None = None
    blocks: dict[str, int] = field(default_factory=dict[str, int])
    last_pass_tree: str | None = None
    pending_pass_tree: str | None = None


def _load_state(folder: Path) -> _State:
    """Read ``state.json``. A missing or damaged file starts fresh state."""
    try:
        data: object = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _State()
    if not is_object(data):
        return _State()
    last = data.get("last_tree_hash")
    raw_blocks = data.get("blocks")
    blocks = (
        {k: v for k, v in raw_blocks.items() if isinstance(v, int)}
        if is_object(raw_blocks)
        else {}
    )
    passed = data.get("last_pass_tree")
    pending = data.get("pending_pass_tree")
    return _State(
        last if isinstance(last, str) else None,
        blocks,
        passed if isinstance(passed, str) else None,
        pending if isinstance(pending, str) else None,
    )


def _make_dir(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(DIR_MODE)


def _save_state(folder: Path, state: _State) -> None:
    """Write ``state.json`` atomically at mode 0644."""
    _make_dir(folder)
    text = _json(asdict(state))
    fd, tmp = tempfile.mkstemp(prefix=".state-", suffix=".json", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        # mkstemp creates 0600; another uid must read this, so chmod before rename.
        Path(tmp).chmod(FILE_MODE)
        Path(tmp).replace(folder / "state.json")
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _append_report(folder: Path, record: Record) -> None:
    _make_dir(folder)
    path = folder / "reports.jsonl"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, FILE_MODE)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        # Windows has no fchmod; the open flags are the mode it can honor.
        if hasattr(os, "fchmod"):
            os.fchmod(fh.fileno(), FILE_MODE)
        fh.write(_json(record) + "\n")


def _timeout() -> float:
    """Return the time cap, which ``AGENT_PRACTICE_SPRAWL_HOOK_TIMEOUT`` can only lower."""
    try:
        wanted = float(os.getenv(TIMEOUT_ENV, ""))
    except ValueError:
        return TIME_CAP
    return min(TIME_CAP, wanted) if wanted > 0 else TIME_CAP


def _recipe(root: Path) -> str | None:
    """The repo's local recipe when its justfile defines one for Agent Practice Sprawl."""
    just = shutil.which("just")
    if just is None or not any((root / name).is_file() for name in JUSTFILES):
        return None
    try:
        done = subprocess.run(
            [just, "--summary"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=SUMMARY_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return APP if done.returncode == 0 and APP in done.stdout.split() else None


def _windows_check(argv: list[str]) -> list[str]:
    """On Windows, run the checkout shim through this Python, not through bash."""
    if os.name != "nt" or not argv:
        return argv
    shim = Path(argv[0])
    main = shim.resolve().parent / "agent_practice_sprawl_main.py"
    if shim.name != "agent-practice-sprawl" or not main.is_file():
        return argv
    return [sys.executable, "-I", str(main), *argv[1:]]


def _command(root: Path) -> tuple[list[str], str]:
    """Return the check argv and the runner name recorded in the report."""
    if (name := _recipe(root)) is not None:
        return ["just", name, "--format", "json"], f"just {name}"
    return [str(SHIM), "check", "--format", "json", "--root", str(root)], str(SHIM)  # fmt: skip


def _command_for(root: Path, state_root: Path) -> tuple[list[str], str, Path]:
    if state_root.resolve() == root.resolve():
        argv, runner = _command(root)
        return argv, runner, root
    if (name := _recipe(state_root)) is not None:
        argv = ["just", name, "--format", "json", "--root", str(root), "--sidecar", str(state_root)]  # fmt: skip
        return argv, f"just {name}", state_root
    argv = [str(SHIM), "check", "--format", "json", "--root", str(root), "--sidecar", str(state_root)]  # fmt: skip
    return argv, str(SHIM), root


@dataclass(frozen=True)
class _Ran:
    returncode: int
    stdout: str
    stderr: str


def _stop_group(proc: subprocess.Popen[str]) -> None:
    """Stop ``proc`` and the processes it started. A process that already exited is fine."""
    if os.name == "nt":
        # start_new_session maps to a new process group. taskkill /T stops that tree.
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)


def _run(
    argv: Sequence[str],
    cwd: Path,
    timeout: float,
    *,
    approval_root: Path | None = None,
    state_root: Path | None = None,
) -> _Ran | None:
    """Run ``argv`` in its own process group; on timeout kill the group, return None.

    Raises ``OSError`` when the command cannot start.
    """
    env = os.environ.copy()
    if APPROVAL_ROOT_ENV in env:
        env[APPROVAL_CONTEXT_ENV] = common.approval_context_for(
            approval_root or cwd, state_root
        )
        if scope := env[APPROVAL_ROOT_ENV]:
            env[APPROVAL_ROOT_ENV] = str(Path(scope).absolute())
    # The hook survives a group kill and can remove the check's scratch files.
    with unwind_on_sigterm(), tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-check-", dir=scratch_dir()) as scratch:  # fmt: skip
        env["TMPDIR"] = scratch
        proc = subprocess.Popen(
            list(argv), cwd=cwd, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True,
        )  # fmt: skip
        try:
            out, err = proc.communicate(timeout=timeout)
        except BaseException as error:
            # Kill the whole group: just and the tools it starts would outlive the wait.
            _stop_group(proc)
            # Wait for the child without reading pipes an escaped process may hold.
            with contextlib.suppress(subprocess.TimeoutExpired):
                _ = proc.wait(timeout=REAP_TIMEOUT)
            if isinstance(error, subprocess.TimeoutExpired):
                return None
            raise
        return _Ran(proc.returncode, out, err)


def _severity(value: object) -> Severity | None:
    if value == "fail":
        return "fail"
    if value == "warn":
        return "warn"
    return None


def _findings(ran: _Ran) -> list[Finding] | str:
    """Parse the check's JSON stdout, or return what was wrong with it."""
    if ran.returncode not in (EXIT_OK, EXIT_REGRESSION):
        lines = ran.stderr.strip().splitlines()
        last = lines[-1] if lines else "no error output"
        return f"exit {ran.returncode}: {last}"
    try:
        data: object = json.loads(ran.stdout)
    except ValueError:
        return "output was not JSON"
    raw = data.get("findings") if is_object(data) else None
    if not is_list(raw):
        return "output had no findings list"
    found: list[Finding] = []
    for item in raw:
        if not is_object(item):
            return "a finding was not an object"
        kind, ident, detail = (item.get(k) for k in ("kind", "identity", "detail"))
        severity = _severity(item.get("severity"))
        if not (
            isinstance(kind, str) and isinstance(ident, str) and isinstance(detail, str)
        ) or (severity is None):
            return "a finding had a bad shape"
        found.append(Finding(kind, ident, detail, severity))
    return found


def _counts(findings: Sequence[Finding]) -> dict[str, int]:
    fails = sum(1 for f in findings if f.severity == "fail")
    return {"fail": fails, "warn": len(findings) - fails}


def _approval_lines(findings: Sequence[Finding]) -> list[str]:
    """One line per ``plan-approval`` warning, capped at ``MAX_SUMMARY_CHANGES``."""
    approvals = [f for f in findings if f.kind == "plan-approval"]
    lines = [f"plan-approval {f.identity}: {f.detail}" for f in approvals]
    lines = lines[:MAX_SUMMARY_CHANGES]
    more = len(approvals) - MAX_SUMMARY_CHANGES
    if more > 0:
        lines.append(f"and {more} more plan-approval warnings")
    return lines


def _summary(findings: Sequence[Finding], log: Path) -> str:
    """Counts, the first ``MAX_SUMMARY_CHANGES`` config-change warnings, then plan approvals."""
    counts = _counts(findings)
    lines = [
        f"agent-practice-sprawl: {counts['fail']} fail, {counts['warn']} warn. See {log}"
    ]
    changes = [f for f in findings if f.kind == "config-change"]
    lines.extend(
        f"config-change {f.identity}: {f.detail}" for f in changes[:MAX_SUMMARY_CHANGES]
    )
    more = len(changes) - MAX_SUMMARY_CHANGES
    if more > 0:
        lines.append(f"and {more} more config-change warnings")
    lines.extend(_approval_lines(findings))
    return "\n".join(lines)


def _block_reason(findings: Sequence[Finding], log: Path) -> str:
    """List only the FAIL findings; warnings are counted and left in the log."""
    shim = shlex.quote(str(SHIM))
    fails = [f for f in findings if f.severity == "fail"]
    warns = len(findings) - len(fails)
    fail_lines = render_text(fails, "enforce").splitlines()[:-1]
    counts = f"{len(fails)} fail, {warns} warn (enforce: blocking)."
    if warns:
        counts += f" The warnings are in {log}."
    advice: list[str] = []
    if any(f.kind != "module-budget" for f in fails):
        advice.append(
            f"Fix each FAIL, or run {shim} accept <section> <identity> "
            "--reason '<at least 5 words>' if the accountable overseer approves."
        )
    if any(f.kind == "module-budget" for f in fails):
        advice.append(
            "accept cannot take a module-budget FAIL: simplify the change, or ask "
            "the accountable overseer to raise that module's budget_lines in agent-practice-sprawl.toml."
        )
    return "\n".join([*fail_lines, *_approval_lines(findings), counts, *advice])


def _remember_block(state: _State, tree: str) -> None:
    state.blocks.pop(tree, None)
    state.blocks[tree] = 1
    while len(state.blocks) > MAX_BLOCK_ENTRIES:
        del state.blocks[next(iter(state.blocks))]


def _event_cwd(event: Mapping[str, object]) -> Path:
    cwd = event.get("cwd")
    return Path(cwd) if isinstance(cwd, str) and cwd else Path.cwd()


def _opt_in_marker(root: Path | None) -> Path | None:
    """The opt-in marker of the repo at ``root``, or None when it has none."""
    if root is None:
        return None
    marker = root / MARKER
    return marker if marker.is_file() else None


def _hook_roots(event: Mapping[str, object]) -> tuple[Path, Path] | str | None:
    """Resolve ``(app_root, state_root)`` for an opted-in repo, error message, or None."""
    try:
        target = resolve_target(_event_cwd(event))
    except ConfigError as error:
        return f"agent-practice-sprawl: {error}"
    root = repo_root(target.app_root)
    state_root = target.state_root if target.sidecar is not None else root
    marker = _opt_in_marker(state_root)
    if root is None or state_root is None or marker is None:
        return None
    if repo_root(state_root) is not None and _tracked(state_root, marker.relative_to(state_root).as_posix()):  # fmt: skip
        return REFUSAL
    return root, state_root


def handle(event: Mapping[str, object], host: str, now: float) -> tuple[int, str]:
    """Run one Stop event. Return the exit code and the stdout JSON text."""
    deadline = time.monotonic() + HOOK_BUDGET
    if host == GROK_HOST and event.get("reason") == SHUTDOWN_REASON:
        return EXIT_OK, ""
    resolved = _hook_roots(event)
    if resolved is None:
        return EXIT_OK, ""
    if isinstance(resolved, str):
        return EXIT_OK, _json({"systemMessage": resolved})
    root, state_root = resolved
    folder = state_dir(root)
    log = folder / "reports.jsonl"
    state = _load_state(folder)
    before = tree_hash(root, state_root=state_root)
    if before == state.last_tree_hash and state.blocks.get(before, 0) == 0:
        return EXIT_OK, ""
    argv, runner, run_cwd = _command_for(root, state_root)
    argv = _windows_check(argv)
    record: Record = {
        "timestamp": datetime.datetime.fromtimestamp(now, datetime.UTC).isoformat(),
        "host": host, "runner": runner, "tree_hash": before,
    }  # fmt: skip
    limit = _timeout()
    try:
        ran = _run(argv, run_cwd, limit, approval_root=root, state_root=state_root)
    except OSError as error:
        reason = f"could not start: {error.strerror or error}"
        _append_report(folder, {**record, "result": "error", "error": reason})
        message = f"agent-practice-sprawl: check failed ({runner}, {reason}). See {log}"
        return EXIT_OK, _json({"systemMessage": message})
    if ran is None:
        _append_report(folder, {**record, "result": "timeout", "counts": {}})
        message = f"agent-practice-sprawl: check timed out after {limit:g} s. See {log}"
        return EXIT_OK, _json({"systemMessage": message})
    parsed = _findings(ran)
    cfg, parsed = _config_for(state_root, parsed)
    mode = _effective_mode(cfg, parsed)
    if isinstance(parsed, str):
        _append_report(folder, {**record, "result": "error", "error": parsed})
        message = f"agent-practice-sprawl: check failed ({runner}, {parsed}). See {log}"
        return EXIT_OK, _json({"systemMessage": message})
    stop = Stop(root, folder, deadline)
    measured = measure_since(stop, cfg, state)
    parsed = [*parsed, *measured.findings]
    tree = tree_hash(root, state_root=state_root)
    result, out, logged = _decide(parsed, mode, state, tree, log)
    note = keep_snapshot(stop, state, measured, (result, parsed))
    state.last_tree_hash = tree
    _save_state(folder, state)
    _append_report(
        folder,
        {
            **record,
            "tree_hash": tree,
            "result": result,
            "counts": _counts(parsed),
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
    parsed: Sequence[Finding], mode: str, state: _State, tree: str, log: Path
) -> tuple[Result, str, Sequence[Finding]]:
    """Pick the result, stdout JSON and findings to log; enforce blocks once per tree."""
    fails = [f for f in parsed if f.severity == "fail"]
    if not fails:
        state.blocks.clear()
    if mode == "enforce" and fails:
        if state.blocks.get(tree, 0) == 0:
            _remember_block(state, tree)
            reason = _block_reason(parsed, log)
            return "blocked", _json({"decision": "block", "reason": reason}), parsed
        message = f"agent-practice-sprawl: {len(fails)} fail still unresolved after one block. See {log}"
        return "unresolved", _json({"systemMessage": message}), fails
    if parsed:
        return "findings", _json({"systemMessage": _summary(parsed, log)}), parsed
    return "ok", "", parsed


def _decode(raw: str) -> dict[str, object]:
    try:
        data: object = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return {}
    return data if is_object(data) else {}


def _log_crash(text: str) -> Path:
    folder = _state_base()
    _make_dir(folder)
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
                out = _json(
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
        code, out = EXIT_OK, _json({"systemMessage": msg})
    if out:
        sys.stdout.write(out + "\n")
    return code
