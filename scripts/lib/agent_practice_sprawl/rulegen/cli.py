"""The ``agent-practice-sprawl rules generate [--diff] [--charters FILE]`` command, and the ``boundaries-native`` source."""

from __future__ import annotations

import difflib
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol

from agent_practice_sprawl.config import load_config, parse_config
from agent_practice_sprawl.files import tracked_files
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.jsonshape import is_list
from agent_practice_sprawl.names import NO_FILE
from agent_practice_sprawl.records import SourceResult
from agent_practice_sprawl.rulegen.charter import RULES_DIR, charted
from agent_practice_sprawl.rulegen.generate import on_disk, rendered_for, stale_rules
from agent_practice_sprawl.rulegen.native import native_findings
from agent_practice_sprawl.target import resolve_target

if TYPE_CHECKING:
    import argparse

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.records import Measurement

HELP: Final = "generate the native boundary rule files from the charters"
EXIT_OK: Final = 0
EXIT_ERROR: Final = 2
KEY: Final = "native-rule-findings"


class Inputs(Protocol):
    """What the source reads from ``sources.SharedInputs``."""

    @property
    def files(self) -> list[str]: ...
    @property
    def state_root(self) -> Path | None: ...


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add ``generate`` and its options under ``agent-practice-sprawl rules``."""
    sub = parser.add_subparsers(dest="rules_command", required=True)
    gen = sub.add_parser("generate", help=HELP)
    gen.add_argument("--root", type=Path, default=None, help="repo root")
    gen.add_argument("--sidecar", type=Path, default=None, help="sidecar dir")
    gen.add_argument(
        "--diff", action="store_true", help="print the diff, write nothing"
    )
    gen.add_argument(
        "--charters", type=Path, default=None, help="charters file to read"
    )


def _diff(old: str | None, new: str | None, path: str) -> str:
    lines = difflib.unified_diff(
        (old or "").splitlines(keepends=True),
        (new or "").splitlines(keepends=True),
        fromfile=path if old is not None else NO_FILE,
        tofile=path if new is not None else NO_FILE,
    )
    return "".join(lines)


def cli_main(args: argparse.Namespace) -> int:
    """Write the rule files, or print their unified diff with ``--diff``."""
    target = resolve_target(args.root, args.sidecar)
    root, state_root = target.app_root, target.state_root
    charters: Path | None = args.charters
    text = None if charters is None else charters.read_text(encoding="utf-8")
    cfg = load_config(state_root) if text is None else parse_config(text)
    want = rendered_for(root, cfg, tracked_files(root, cfg))
    have = on_disk(state_root)
    changed = [p for p in sorted({*want, *have}) if want.get(p) != have.get(p)]
    as_diff: bool = args.diff
    limit = state_root.resolve() / RULES_DIR
    escapes = [p for p in changed if not (limit / p).resolve().is_relative_to(limit)]
    if escapes and not as_diff:
        sys.stderr.write(
            f"agent-practice-sprawl: error: {escapes} resolve outside {limit}\n"
        )
        return EXIT_ERROR
    for path in changed:
        target_path = state_root / RULES_DIR / path
        if as_diff:
            sys.stdout.write(
                _diff(have.get(path), want.get(path), f"{RULES_DIR}/{path}")
            )
        elif path in want:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_text(want[path], encoding="utf-8")
        else:
            target_path.unlink()
    return EXIT_OK


def native_source(root: Path, cfg: Config, shared: Inputs) -> SourceResult:
    """``rules-stale`` and the native tools' findings, stored as rows."""
    rules_root = root if shared.state_root is None else shared.state_root
    if not charted(cfg) and not (rules_root / RULES_DIR).is_dir():
        return SourceResult(counts={}, extra={})
    found = [
        *stale_rules(root, cfg, shared.files, state_root=rules_root),
        *native_findings(root, cfg, shared.files, state_root=rules_root),
    ]
    rows = [[f.kind, f.identity, f.detail, f.severity] for f in found]
    return SourceResult(counts={}, extra={KEY: rows} if rows else {})


def native_rule_findings(m: Measurement) -> list[Finding]:
    """The findings ``native_source`` stored in ``m.extra``."""
    rows = m.extra.get(KEY)
    findings: list[Finding] = []
    for row in rows if is_list(rows) else []:
        if is_list(row) and len(row) == 4:
            kind, identity, detail, severity = row
            level = "fail" if severity == "fail" else "warn"
            findings.append(Finding(str(kind), str(identity), str(detail), level))
    return findings
