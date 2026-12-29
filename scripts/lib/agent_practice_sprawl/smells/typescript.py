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
from agent_practice_sprawl.readers.tools import ToolResult, failed, run_tool
from agent_practice_sprawl.root import TOOL_ROOT
from agent_practice_sprawl.smells.catalogue import SECTION_PREFIX, rule_index
from agent_practice_sprawl.smells.common import (
    Counts,
    Tally,
    batches,
    is_int,
    tool_rules,
    unparsed,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from agent_practice_sprawl.readers.functions import FunctionMetric
    from agent_practice_sprawl.smells.catalogue import Smell

ESLINT_ENV: Final = "AGENT_PRACTICE_SPRAWL_ESLINT"
ESLINT_DEFAULT: Final = (
    "npx",
    "--yes",
    "-p",
    "eslint@10.15.0",
    "-p",
    "eslint-plugin-sonarjs@4.2.2",
    "-p",
    "typescript-eslint@8.73.0",
    "eslint",
)
PINS: Final = {
    name: version
    for name, _, version in (
        pin.rpartition("@") for pin in ESLINT_DEFAULT if "@" in pin[1:]
    )
}
"""Package name to exact version, read from ``ESLINT_DEFAULT`` so the pins live once."""
# 180 s leaves room for a cold npx install of the pinned ESLint packages on Windows;
# run_sources still caps this call with its per-source tool_deadline during check.
TOOL_TIMEOUT: Final = 180.0
ESLINT = "eslint"
TEMPLATE: Final = TOOL_ROOT / "rules" / "smells" / "eslint.config.template.mjs"
PLACEHOLDER: Final = "__RULES__"
PINS_PLACEHOLDER: Final = "__PINS__"
IGNORED_DIR: Final = "node_modules"
EXTENSIONS: Final = {
    "typescript": (".ts", ".tsx", ".mts", ".cts"),
    "javascript": (".js", ".jsx", ".mjs", ".cjs"),
}
THRESHOLD_RULES: Final = frozenset({"sonarjs/cognitive-complexity"})
FLAT_RULES: Final = frozenset({"sonarjs/no-commented-code"})
NO_EMPTY: Final = "no-empty"
"""Rules the generated config can enable. None of them needs type information.

A rule the catalogue lists for ESLint that is not here is not run, so its smell
has no ESLint findings. That is how a rule needing type information is skipped.
"""


class _OutputError(ValueError):
    """ESLint's report does not have the expected shape."""


def _rule_config(rule: str, threshold: int | None) -> object | None:
    """Return the config value for ``rule``, or ``None`` when it cannot run."""
    if rule in THRESHOLD_RULES:
        return None if threshold is None else ["error", threshold]
    if rule == NO_EMPTY:
        return ["error", {"allowEmptyCatch": False}]
    if rule in FLAT_RULES:
        return "error"
    return None


def _config_text(rules: dict[str, str], cat: dict[str, Smell]) -> str | None:
    """Fill the template with the runnable rules; ``None`` when there are none."""
    chosen: dict[str, object] = {}
    for rule, smell_id in sorted(rules.items()):
        value = _rule_config(rule, cat[smell_id].threshold)
        if value is not None:
            chosen[rule] = value
    if not chosen:
        return None
    template = TEMPLATE.read_text(encoding="utf-8")
    return template.replace(PLACEHOLDER, json.dumps(chosen)).replace(
        PINS_PLACEHOLDER, json.dumps(PINS)
    )


def _extensions(cat: dict[str, Smell], rules: dict[str, str]) -> tuple[str, ...]:
    """File suffixes of the languages the enabled ESLint rules cover."""
    names: set[str] = set()
    for smell_id in set(rules.values()):
        for source in cat[smell_id].sources:
            if source.tool == ESLINT:
                names.update(source.languages)
    return tuple(
        suffix for name in sorted(names) for suffix in EXTENSIONS.get(name, ())
    )


def _messages(text: str, root: Path) -> list[tuple[str, int, str | None, bool]]:
    """Return ``(path, line, rule id, is fatal)`` for each ESLint message."""
    data: object = json.loads(text)
    if not is_list(data):
        raise _OutputError("eslint report is not a list")
    found: list[tuple[str, int, str | None, bool]] = []
    for entry in data:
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
            found.append((path, line, rule, message.get("fatal") is True))
    return found


def _scan(
    root: Path,
    files: Sequence[str],
    config: Path,
    rules: dict[str, str],
    tally: Tally,
) -> ToolResult | None:
    """Run ESLint on ``files``; return its failed ``ToolResult``, else ``None``."""
    resolved = root.resolve()
    for batch in batches(files):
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
            messages = _messages(result.stdout, resolved)
        except ValueError:
            return failed("eslint: unparseable output")
        broken = {path for path, _, _, fatal in messages if fatal}
        if broken:
            return unparsed(ESLINT, broken)
        skipped = {path for path, _, rule, _ in messages if rule is None}
        if skipped:
            return failed(f"eslint: could not check {', '.join(sorted(skipped))}")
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
    text = _config_text(rules, cat)
    if text is None:
        return {}
    runnable = {
        rule: smell_id
        for rule, smell_id in rules.items()
        if _rule_config(rule, cat[smell_id].threshold) is not None
    }
    suffixes = _extensions(cat, runnable)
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
