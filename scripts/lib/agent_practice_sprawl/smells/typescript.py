"""TypeScript and JavaScript smells from ESLint.

ESLint runs through ``npx`` with pinned plugins and a generated flat config, so
the repo needs no ``node_modules`` and its own ESLint config is never read. The
config enables only rules that need no type information. Every finding is
mapped to its smell through ``rule_index``, and each smell reports in its own
section ``smell-<id>`` with the identity ``<path>::<enclosing function>``.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import relative_posix
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.readers.tools import run_tool
from agent_practice_sprawl.smells.catalogue import SECTION_PREFIX, rule_index
from agent_practice_sprawl.smells.common import (
    Counts,
    Tally,
    batches,
    is_int,
    tool_rules,
    unparsed,
)
from agent_practice_sprawl.smells.eslint_config import (
    ESLINT,
    ESLINT_DEFAULT,
    config_text,
    extensions,
    rule_config,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator, Sequence

    from agent_practice_sprawl.readers.functions import FunctionMetric
    from agent_practice_sprawl.smells.entries import Smell

ESLINT_ENV: Final = "AGENT_PRACTICE_SPRAWL_ESLINT"
# 180 s leaves room for a cold npx install of the pinned ESLint packages on Windows;
# run_sources still caps this call with its per-source tool_deadline during check.
TOOL_TIMEOUT: Final = 180.0
IGNORED_DIR: Final = "node_modules"


class _OutputError(ValueError):
    """ESLint's report does not have the expected shape."""


type _Message = tuple[str, int, str | None, bool]
"""``(path, line, rule id, is fatal)``"""


def _file_messages(entry: object, root: Path) -> Iterator[_Message]:
    """The messages of one file in ESLint's report."""
    if not is_object(entry):
        raise _OutputError("eslint entry is not an object")
    name, messages = entry.get("filePath"), entry.get("messages")
    if not isinstance(name, str) or not is_list(messages):
        raise _OutputError("eslint entry has no file or messages")
    path = relative_posix(name, root)
    for message in messages:
        if not is_object(message):
            raise _OutputError("eslint message is not an object")
        rule, line = message.get("ruleId"), message.get("line", 0)
        if (rule is not None and not isinstance(rule, str)) or not is_int(line):
            raise _OutputError("eslint message has a bad rule or line")
        yield path, line, rule, message.get("fatal") is True


def _messages(text: str, root: Path) -> list[_Message]:
    data: object = json.loads(text)
    if not is_list(data):
        raise _OutputError("eslint report is not a list")
    return [message for entry in data for message in _file_messages(entry, root)]


def _run_eslint(
    root: Path, batch: Sequence[str], config: Path
) -> list[_Message] | ToolResult:
    """ESLint's messages on ``batch``, or a failure when it could not check a file."""
    result = run_tool(
        ESLINT_ENV,
        ESLINT_DEFAULT,
        [
            "--no-config-lookup",
            "-c",
            str(config),
            "--no-inline-config",
            "--no-warn-ignored",
            "-f",
            "json",
            *batch,
        ],
        root,
        TOOL_TIMEOUT,
        ok_codes=(0, 1),
    )
    if not result.ok:
        return result
    try:
        messages = _messages(result.stdout, root.resolve())
    except ValueError:
        return failed("eslint: unparseable output")
    if broken := {path for path, _, _, fatal in messages if fatal}:
        return unparsed(ESLINT, broken)
    if skipped := {path for path, _, rule, _ in messages if rule is None}:
        return failed(f"eslint: could not check {', '.join(sorted(skipped))}")
    return messages


def _scan(
    root: Path,
    files: Sequence[str],
    config: Path,
    rules: dict[str, str],
    tally: Tally,
) -> ToolResult | None:
    """Run ESLint on ``files``; return its failed ``ToolResult``, else ``None``."""
    for batch in batches(files):
        messages = _run_eslint(root, batch, config)
        if isinstance(messages, ToolResult):
            return messages
        for path, line, rule, _ in messages:
            smell_id = rules.get(rule) if rule is not None else None
            if smell_id is not None:
                tally.add(smell_id, path, line)
    return None


def ts_smells(
    root: Path,
    files: Sequence[str],
    cat: dict[str, Smell],
    funcs: Sequence[FunctionMetric],
    *,
    test_files: Collection[str] = (),
) -> Counts | ToolResult:
    """Count TypeScript and JavaScript smells in ``files`` (repo-relative).

    The result maps ``smell-<id>`` to ``{<path>::<function>: count}``. Every
    smell that is not ``off`` and whose ESLint rule can run gets a section,
    empty when nothing was found. A smell that is ``off`` gets none, and ESLint
    is not run when none of its smells is on or no listed file is a TypeScript
    or JavaScript file. Files under a ``node_modules`` directory are skipped.
    A file ESLint cannot parse, or ESLint failing to run, returns a failed
    ``ToolResult`` and no counts.
    """
    index = rule_index(cat)
    rules = tool_rules(cat, index, ESLINT)
    text = config_text(rules, cat)
    if text is None:
        return {}
    runnable = {
        rule: smell_id
        for rule, smell_id in rules.items()
        if rule_config(rule, cat[smell_id].threshold) is not None
    }
    suffixes = extensions(cat, runnable)
    selected = [
        path
        for path in files
        if path.endswith(suffixes) and IGNORED_DIR not in PurePosixPath(path).parts
    ]
    missing = [path for path in selected if not (root / path).is_file()]
    if missing:
        return failed(f"ts smells: listed files not found: {', '.join(missing)}")
    sections = {SECTION_PREFIX + smell for smell in runnable.values()}
    tally = Tally(funcs, test_files, cat)
    if selected:
        with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-eslint-") as tmp:
            config = Path(tmp) / "eslint.config.mjs"
            config.write_text(text, encoding="utf-8")
            failure = _scan(root, selected, config, runnable, tally)
        if failure is not None:
            return failure
    return {name: dict(tally.counts.get(name, {})) for name in sorted(sections)}
