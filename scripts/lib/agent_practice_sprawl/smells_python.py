"""Python smells from ruff, pydoclint and complexipy.

Every finding is mapped to its smell through ``rule_index``, so the catalogue
alone says which rule belongs to which smell. Each smell reports in its own
section ``smell-<id>``, with the identity ``<path>::<enclosing function>``
(``<module>`` at top level) mapped to a count of findings.
"""

from __future__ import annotations

import json
import re
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.files import relative_posix
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.smells import (
    CATALOGUE_PATH,
    SECTION_PREFIX,
    load_catalogue,
    rule_index,
)
from agent_practice_sprawl.smells_common import (
    Counts,
    Tally,
    batches,
    is_int,
    tool_rules,
)
from agent_practice_sprawl.tools import ToolResult, failed, run_tool

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.functions import FunctionMetric
    from agent_practice_sprawl.records import Measurement
    from agent_practice_sprawl.smells import Smell

RUFF_ENV: Final = "AGENT_PRACTICE_SPRAWL_RUFF"
RUFF_DEFAULT: Final = ("uvx", "ruff@0.17.6")
PYDOCLINT_ENV: Final = "AGENT_PRACTICE_SPRAWL_PYDOCLINT"
PYDOCLINT_DEFAULT: Final = ("uvx", "pydoclint==0.12.0")
"""pydoclint parses with the interpreter that runs it, so it runs under the
repo's minimum Python (``pydoclint_command``). ruff and complexipy have their
own parsers: ruff with ``--isolated`` and no ``--target-version`` accepts the
newest syntax, and complexipy does too, so they get no version (Ruling 1b-Y)."""
_MINIMUM: Final = re.compile(r"^\s*(?:>=|~=|==)\s*(3\.\d+)")
COMPLEXIPY_ENV: Final = "AGENT_PRACTICE_SPRAWL_COMPLEXIPY"
COMPLEXIPY_DEFAULT: Final = ("uvx", "complexipy==9.0.0")
TOOL_TIMEOUT: Final = 15.0
RUFF = "ruff"
PYDOCLINT = "pydoclint"
COMPLEXIPY = "complexipy"
COGNITIVE_RULE: Final = "cognitive-complexity"
RUFF_SYNTAX_CODE: Final = "invalid-syntax"
PYDOCLINT_SYNTAX_CODE: Final = "DOC002"
_PYDOCLINT_LINE: Final = re.compile(r"^(?P<path>.+?):(?P<line>\d+): (?P<code>DOC\d+):")
_COMPLEXIPY_FAIL: Final = re.compile(
    r"Failed to process (?P<path>.+?) - Please check file/folder exists"
    r" or check syntax"
)
UNPARSED_NOTES: Final = "unparsed-notes"
"""Extra key. One line per file a Python parser left out because it could not
parse that file. The source still ran, and ``check`` prints each line as INFO."""
UNPARSED_PATHS: Final = "unparsed-paths"
"""Extra key. Tool name to the paths it left out. Hidden from JSON. ``check``
reads it after renames, because the notes alone are not paths."""
_PYTHON_TOOLS: Final = frozenset({RUFF, PYDOCLINT, COMPLEXIPY})


@dataclass
class UnparsedFiles:
    """Files a parser left out, keyed by the tool that could not read them."""

    by_tool: dict[str, set[str]] = field(default_factory=dict)

    def add(self, tool: str, paths: Collection[str]) -> None:
        if paths:
            self.by_tool.setdefault(tool, set()).update(paths)

    def note_lines(self) -> list[str]:
        """One warning per file, naming the tool and the path."""
        return [
            f"{tool} left out {path}: cannot parse it"
            for tool, paths in sorted(self.by_tool.items())
            for path in sorted(paths)
        ]


def restore_unparsed(
    counts: Counts,
    skipped: UnparsedFiles,
    baseline: Baseline | None,
    cat: Mapping[str, Smell],
) -> None:
    """Put baseline counts back for a file every Python tool of that smell skipped.

    ``improve`` drops an identity the measurement does not contain. A file
    left out of every tool that feeds a smell would look fixed. When any of
    those tools still measured the file, the measured count stays.
    """
    if baseline is None or not skipped.by_tool:
        return
    for smell in cat.values():
        tools = frozenset(
            source.tool for source in smell.sources if source.tool in _PYTHON_TOOLS
        )
        if not tools:
            continue
        section = SECTION_PREFIX + smell.id
        measured = counts.get(section)
        known = baseline.sections.get(section)
        if measured is None or not known:
            continue
        for ident, entry in known.items():
            path = ident.split(ID_SEP, 1)[0]
            if all(path in skipped.by_tool.get(tool, ()) for tool in tools):
                measured.setdefault(ident, entry.value)


def keep_unparsed_after_moves(m: Measurement, moved: Baseline, cfg: Config) -> None:
    """Put skipped-file counts on the identities ``follow_moves`` renamed.

    ``restore_unparsed`` matches the baseline paths it is given. Measure runs
    it before renames, so a file skipped under its new path is still missing
    from the counts. ``improve`` would then drop the renamed entry.
    """
    raw = m.extra.get(UNPARSED_PATHS)
    if not is_object(raw):
        return
    skipped = UnparsedFiles()
    for tool, paths in raw.items():
        if is_list(paths):
            skipped.add(tool, [path for path in paths if isinstance(path, str)])
    if skipped.by_tool:
        restore_unparsed(m.counts, skipped, moved, load_catalogue(CATALOGUE_PATH, cfg))


class _OutputError(ValueError):
    """A tool's output does not have the expected shape."""


def _ruff_findings(text: str, root: Path) -> list[tuple[str, int, str]]:
    """Return ``(path, line, code)`` for each ruff finding, syntax errors included."""
    data: object = json.loads(text)
    if not is_list(data):
        raise _OutputError("ruff report is not a list")
    found: list[tuple[str, int, str]] = []
    for item in data:
        if not is_object(item):
            raise _OutputError("ruff finding is not an object")
        code, name = item.get("code"), item.get("filename")
        location = item.get("location")
        row = location.get("row") if is_object(location) else None
        if code is None:
            code = RUFF_SYNTAX_CODE
        if not isinstance(code, str) or not isinstance(name, str) or not is_int(row):
            raise _OutputError("ruff finding has no code, file or row")
        found.append((relative_posix(name, root), row, code))
    return found


def smell_for_code(rules: Mapping[str, str], code: str) -> str | None:
    """The smell of a reported ruff ``code``: an exact entry, else the longest prefix.

    A smell defined by a prefix such as ``PERF`` owns every code that starts
    with it, such as ``PERF401``.
    """
    for length in range(len(code), 0, -1):
        smell_id = rules.get(code[:length])
        if smell_id is not None:
            return smell_id
    return None


def _scan_ruff(
    root: Path,
    files: Sequence[str],
    rules: dict[str, str],
    tally: Tally,
    unparsed: UnparsedFiles,
) -> ToolResult | None:
    """Run ruff on ``files``; return its failed ``ToolResult``, else ``None``.

    A file ruff reports as ``invalid-syntax`` is left out of the counts and
    recorded on ``unparsed``. Other files in the same run still count.
    """
    if not rules or not files:
        return None
    resolved = root.resolve()
    for batch in batches(files):
        result = run_tool(
            RUFF_ENV,
            RUFF_DEFAULT,
            [
                "check",
                "--isolated",
                "--no-cache",
                "--ignore-noqa",
                "--select",
                ",".join(sorted(rules)),
                "--output-format",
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
            findings = _ruff_findings(result.stdout, resolved)
        except ValueError:
            return failed("ruff: unparseable output")
        broken = {path for path, _, code in findings if code == RUFF_SYNTAX_CODE}
        unparsed.add(RUFF, broken)
        for path, line, code in findings:
            if path in broken:
                continue
            smell_id = smell_for_code(rules, code)
            if smell_id is not None:
                tally.add(smell_id, path, line)
    return None


def requires_python(root: Path) -> str | None:
    """Return the ``X.Y`` minimum of ``[project] requires-python``, or ``None``.

    The minimum is the first ``>=``, ``~=`` or ``==`` clause, such as ``3.14``
    from ``>=3.14``. A missing or unreadable ``pyproject.toml``, no such key,
    or no such clause gives ``None``.
    """
    try:
        text = (root / "pyproject.toml").read_text(encoding="utf-8")
        data: dict[str, object] = tomllib.loads(text)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    project = data.get("project")
    spec = project.get("requires-python") if is_object(project) else None
    if not isinstance(spec, str):
        return None
    for clause in spec.split(","):
        found = _MINIMUM.match(clause)
        if found is not None:
            return found.group(1)
    return None


def pydoclint_command(root: Path) -> tuple[str, ...]:
    """The default pydoclint command, run by uv under the repo's minimum Python.

    Without one, uv picks its default interpreter. ``AGENT_PRACTICE_SPRAWL_PYDOCLINT``
    still replaces the whole command.
    """
    version = requires_python(root)
    if version is None:
        return PYDOCLINT_DEFAULT
    return (PYDOCLINT_DEFAULT[0], "--python", version, *PYDOCLINT_DEFAULT[1:])


def _tally_pydoclint(
    result: ToolResult,
    rules: dict[str, str],
    tally: Tally,
    unparsed: UnparsedFiles,
) -> ToolResult | None:
    """Count one pydoclint run's violations, or return why they cannot be read.

    A ``DOC002`` line leaves that file out and records it on ``unparsed``.
    A run that exits non-zero with no violation lines is still a tool failure.
    """
    matches = [
        match
        for text in result.stdout.splitlines()
        if (match := _PYDOCLINT_LINE.match(text)) is not None
    ]
    if result.returncode != 0 and not matches:
        last = next(
            (t.strip() for t in reversed(result.stdout.splitlines()) if t.strip()),
            "",
        )
        return failed(f"pydoclint: no report in its output: {last[:100]}")
    broken = {
        PurePosixPath(match["path"]).as_posix()
        for match in matches
        if match["code"] == PYDOCLINT_SYNTAX_CODE
    }
    unparsed.add(PYDOCLINT, broken)
    for match in matches:
        path = PurePosixPath(match["path"]).as_posix()
        if path in broken:
            continue
        smell_id = rules.get(match["code"])
        if smell_id is not None:
            tally.add(smell_id, path, int(match["line"]))
    return None


def _scan_pydoclint(
    root: Path,
    files: Sequence[str],
    rules: dict[str, str],
    tally: Tally,
    unparsed: UnparsedFiles,
) -> ToolResult | None:
    if not rules or not files:
        return None
    with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-pydoclint-") as tmp:
        config = Path(tmp) / "empty.toml"
        config.write_text("[tool.pydoclint]\n", encoding="utf-8")
        config.chmod(0o644)
        for batch in batches(files):
            result = run_tool(
                PYDOCLINT_ENV,
                pydoclint_command(root),
                [
                    "--config",
                    str(config),
                    "--style=google",
                    "--check-return-types=False",
                    "--quiet",
                    "--show-filenames-in-every-violation-message=True",
                    *batch,
                ],
                root,
                TOOL_TIMEOUT,
                ok_codes=(0, 1),
                stderr_to_stdout=True,
            )
            if not result.ok:
                return result
            failure = _tally_pydoclint(result, rules, tally, unparsed)
            if failure is not None:
                return failure
    return None


def _complexity_rows(text: str) -> list[tuple[str, int, int]]:
    """Return ``(path, first line, cognitive complexity)`` per function."""
    data: object = json.loads(text)
    if not is_list(data):
        raise _OutputError("complexipy report is not a list")
    rows: list[tuple[str, int, int]] = []
    for item in data:
        if not is_object(item):
            raise _OutputError("complexipy entry is not an object")
        path, line, score = (
            item.get("path"),
            item.get("line_start"),
            item.get("complexity"),
        )
        if not isinstance(path, str) or not is_int(line) or not is_int(score):
            raise _OutputError("complexipy entry has no path, line or score")
        rows.append((path, line, score))
    return rows


def _complexipy_failed(text: str, files: Collection[str]) -> set[str]:
    """Paths in ``files`` that complexipy said it could not process."""
    known = set(files)
    found: set[str] = set()
    for match in _COMPLEXIPY_FAIL.finditer(text):
        raw = PurePosixPath(match.group("path").strip()).as_posix().removeprefix("./")
        if raw in known:
            found.add(raw)
            continue
        for name in known:
            if raw.endswith("/" + name):
                found.add(name)
                break
    return found


def _tally_complexity(
    rows: Sequence[tuple[str, int, int]],
    smell: Smell,
    tally: Tally,
    skipped: Collection[str],
) -> None:
    """Count functions over the threshold, except files in ``skipped``."""
    if smell.threshold is None:
        return
    for path, line, score in rows:
        posix = PurePosixPath(path).as_posix()
        if posix in skipped or score <= smell.threshold:
            continue
        tally.add(smell.id, posix, line)


def _report_text(report: Path) -> str | ToolResult | None:
    """Read a complexipy report. ``None`` means the file was not written."""
    try:
        return report.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError):
        return failed("complexipy: unparseable output")


def _parsed_rows(text: str) -> list[tuple[str, int, int]] | ToolResult:
    try:
        return _complexity_rows(text)
    except ValueError:
        return failed("complexipy: unparseable output")


def _named_complexipy_failures(
    result: ToolResult,
    text: str | None,
    batch: Sequence[str],
) -> tuple[set[str], list[tuple[str, int, int]]] | ToolResult:
    """Files complexipy refused, plus the report rows of the files it read.

    A run that names no file in the batch, or that writes no readable report,
    returns the tool failure.
    """
    broken = _complexipy_failed(f"{result.stdout}\n{result.stderr}", set(batch))
    if not broken or text is None:
        return result
    rows = _parsed_rows(text)
    if isinstance(rows, ToolResult):
        return rows
    return broken, rows


def _scan_complexipy_batch(
    root: Path,
    batch: Sequence[str],
    smell: Smell,
    tally: Tally,
    unparsed: UnparsedFiles,
) -> ToolResult | None:
    with tempfile.TemporaryDirectory(prefix="sprawl-complexipy-") as tmp:
        report = Path(tmp) / "report.json"
        result = run_tool(
            COMPLEXIPY_ENV,
            COMPLEXIPY_DEFAULT,
            [
                "--isolated",
                "--no-ignore",
                "--ignore-complexity",
                "--quiet",
                "--color",
                "no",
                "--output-format",
                "json",
                "--output",
                str(report),
                *batch,
            ],
            root,
            TOOL_TIMEOUT,
            keep_output=True,
        )
        text = _report_text(report)
        if isinstance(text, ToolResult):
            return text
        if not result.ok:
            counted = _named_complexipy_failures(result, text, batch)
            if isinstance(counted, ToolResult):
                return counted
            broken, parsed = counted
            unparsed.add(COMPLEXIPY, broken)
            _tally_complexity(parsed, smell, tally, broken)
            return None
        if text is None:
            return failed("complexipy: no report written")
        rows = _parsed_rows(text)
        if isinstance(rows, ToolResult):
            return rows
        _tally_complexity(rows, smell, tally, ())
    return None


def _scan_complexipy(
    root: Path,
    files: Sequence[str],
    smell: Smell | None,
    tally: Tally,
    unparsed: UnparsedFiles,
) -> ToolResult | None:
    """Count each function whose cognitive complexity is above the threshold.

    The identity's count is 1 per function over the limit, whatever its score.
    A file complexipy cannot process is left out and recorded on ``unparsed``.
    The report's other files still count. A run that fails without naming a
    file, or that writes no report, still fails the source.
    """
    if smell is None or smell.threshold is None or not files:
        return None
    for batch in batches(files):
        failure = _scan_complexipy_batch(root, batch, smell, tally, unparsed)
        if failure is not None:
            return failure
    return None


def _cognitive_smell(
    cat: dict[str, Smell], index: Mapping[tuple[str, str], str]
) -> Smell | None:
    """The cognitive-complexity smell, or ``None`` when absent or ``off``."""
    smell_id = index.get((COMPLEXIPY, COGNITIVE_RULE))
    smell = cat[smell_id] if smell_id is not None else None
    if smell is not None and smell.severity == "off":
        return None
    return smell


def python_smells(
    root: Path,
    files: Sequence[str],
    cat: dict[str, Smell],
    funcs: Sequence[FunctionMetric],
    *,
    test_files: Collection[str] = (),
    unparsed: UnparsedFiles | None = None,
) -> Counts | ToolResult:
    """Count Python smells in ``files`` (repo-relative) per smell, then identity.

    The result maps ``smell-<id>`` to ``{<path>::<function>: count}``. Every
    smell that is not ``off`` and whose tool ran gets a section, empty when
    nothing was found. A smell that is ``off`` gets none, and a tool whose
    smells are all ``off`` is not run. Comment smells ignore ``test_files``.
    A file ruff marks ``invalid-syntax``, pydoclint marks ``DOC002``, or
    complexipy says it failed to process, is left out of that tool's counts.
    Pass ``unparsed`` to record those files.
    A tool that cannot run, or whose output cannot be read, returns its failed
    ``ToolResult`` and no counts, so a partial result never looks complete.
    """
    python = [path for path in files if path.endswith(".py")]
    missing = [path for path in python if not (root / path).is_file()]
    if missing:
        return failed(f"python smells: listed files not found: {', '.join(missing)}")
    noted = unparsed if unparsed is not None else UnparsedFiles()
    index = rule_index(cat)
    tally = Tally(funcs, test_files, cat)
    ruff_rules = tool_rules(cat, index, RUFF)
    doc_rules = tool_rules(cat, index, PYDOCLINT)
    cognitive = _cognitive_smell(cat, index)
    for failure in (
        _scan_ruff(root, python, ruff_rules, tally, noted),
        _scan_pydoclint(root, python, doc_rules, tally, noted),
        _scan_complexipy(root, python, cognitive, tally, noted),
    ):
        if failure is not None:
            return failure
    sections = {SECTION_PREFIX + smell for smell in ruff_rules.values()}
    sections.update(SECTION_PREFIX + smell for smell in doc_rules.values())
    if cognitive is not None:
        sections.add(SECTION_PREFIX + cognitive.id)
    return {name: dict(tally.counts.get(name, {})) for name in sorted(sections)}
