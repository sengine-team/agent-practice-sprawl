from __future__ import annotations

import re
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.sidecar import ConfigError
from agent_practice_sprawl.smells.catalogue import (
    FULL_SUFFIX,
    load_catalogue,
    rule_index,
)
from agent_practice_sprawl.smells.combine import PRODUCER_OF_TOOL
from agent_practice_sprawl.smells.common import LANGUAGE_SUFFIXES

RULES = Path(__file__).resolve().parents[2] / "rules" / "smells"
CATALOGUE = RULES / "catalogue.toml"
FUNCTION_SMELLS = {
    "too-many-parameters": 5,
    "too-many-returns": 6,
    "deep-nesting": 5,
    "complex-boolean": 5,
    "cognitive-complexity": 15,
    "file-complexity": 50,
}


SMELL_IDS = {
    "swallowed-exception",
    "or-true",
    "placeholder",
    "hedging-comment",
    "narrating-comment",
    "changelog-comment",
    "commented-out-code",
    "todo-without-owner",
    "numbered-name",
    "vague-name",
    "suppression",
    "doc-signature-mismatch",
    "skipped-test",
    "test-without-assertion",
    "too-many-parameters",
    "too-many-returns",
    "deep-nesting",
    "complex-boolean",
    "cognitive-complexity",
    "file-complexity",
    "perf",
    "furb",
    "async",
}


def test_every_smell_has_source_and_fix() -> None:
    entries = tomllib.loads(CATALOGUE.read_text())["smell"]
    assert {entry["id"] for entry in entries} == SMELL_IDS
    assert len(entries) == len(SMELL_IDS)
    for entry in entries:
        assert entry["source"].strip(), entry["id"]
        assert entry["fix"].strip(), entry["id"]
        assert entry["severity"] == "warn"
        assert entry["tool"] in {
            "ruff",
            "pydoclint",
            "eslint",
            "ast-grep",
            "lizard",
            "complexipy",
        }
        assert ("threshold" in entry) == (entry["id"] in FUNCTION_SMELLS)
        want = "fail" if entry["id"] in FUNCTION_SMELLS else "warn"
        if entry["id"] in {
            "swallowed-exception",
            "placeholder",
            "test-without-assertion",
        }:
            want = "fail"
        assert entry["suggested"] == want, entry["id"]


def test_default_catalogue_values() -> None:
    catalogue = load_catalogue(CATALOGUE, parse_config("[growth]\n"))
    for smell_id, threshold in FUNCTION_SMELLS.items():
        assert catalogue[smell_id].threshold == threshold
    assert {smell.severity for smell in catalogue.values()} == {"warn"}


def test_override_changes_severity_and_threshold() -> None:
    cfg = parse_config(
        "[smells.too-many-parameters]\nseverity = 'fail'\nthreshold = 7\n"
        "[smells.placeholder]\nseverity = 'off'\n"
        "[sections.smell-deep-nesting]\nseverity = 'fail'\n"
        "[smells.vague-name]\nseverity = 'warn'\n"
        "[sections.smell-vague-name]\nseverity = 'warn'\n"
    )
    catalogue = load_catalogue(CATALOGUE, cfg)
    assert catalogue["too-many-parameters"].severity == "fail"
    assert catalogue["too-many-parameters"].threshold == 7
    assert catalogue["placeholder"].severity == "off"
    assert catalogue["deep-nesting"].severity == "fail"
    assert catalogue["vague-name"].severity == "warn"


def test_unknown_override_id_is_config_error() -> None:
    cfg = parse_config("[smells.no-such-smell]\nseverity = 'fail'\n")
    with pytest.raises(ConfigError, match="no-such-smell"):
        load_catalogue(CATALOGUE, cfg)


def test_conflicting_severities_are_config_error() -> None:
    cfg = parse_config(
        "[smells.placeholder]\nseverity = 'off'\n"
        "[sections.smell-placeholder]\nseverity = 'fail'\n"
    )
    with pytest.raises(ConfigError, match="conflicts"):
        load_catalogue(CATALOGUE, cfg)


def test_threshold_on_smell_without_one_is_config_error() -> None:
    cfg = parse_config("[smells.placeholder]\nthreshold = 3\n")
    with pytest.raises(ConfigError, match="no threshold"):
        load_catalogue(CATALOGUE, cfg)


def test_bad_smell_override_values_rejected() -> None:
    with pytest.raises(ConfigError, match="severity"):
        parse_config("[smells.placeholder]\nseverity = 'loud'\n")
    with pytest.raises(ConfigError, match="threshold"):
        parse_config("[smells.deep-nesting]\nthreshold = 'x'\n")


def test_decisions_file_covers_22_gaps() -> None:
    lines = (RULES / "DECISIONS.md").read_text().splitlines()
    numbers = [
        int(match.group(1))
        for line in lines
        if (match := re.match(r"- Gap (\d+):", line))
    ]
    assert numbers == list(range(1, 23))
    assert sum(line.startswith("- Gap") for line in lines) == 22


def test_negative_threshold_rejected_but_zero_allowed() -> None:
    with pytest.raises(ConfigError, match="negative"):
        parse_config("[smells.deep-nesting]\nthreshold = -1\n")
    assert parse_config("[smells.deep-nesting]\nthreshold = 0\n").smells


def test_rule_index_lists_every_linter_rule() -> None:
    index = rule_index(load_catalogue(CATALOGUE, parse_config("[growth]\n")))
    named = {
        ("ruff", rule): smell
        for rule, smell in {
            "BLE001": "swallowed-exception",
            "S110": "swallowed-exception",
            "ERA001": "commented-out-code",
            "TD002": "todo-without-owner",
            "TD003": "todo-without-owner",
        }.items()
    }
    named.update(
        {
            ("eslint", "no-empty"): "swallowed-exception",
            ("eslint", "sonarjs/no-commented-code"): "commented-out-code",
            ("ast-grep", "smell-todo-without-owner-bash"): "todo-without-owner",
            ("lizard", "parameter_count"): "too-many-parameters",
            ("ast-grep", "smell-swallowed-exception-cpp"): "swallowed-exception",
            ("ast-grep", "smell-or-true-bash"): "or-true",
            ("lizard", "nesting_depth"): "deep-nesting",
            ("lizard", "file-ccn-sum"): "file-complexity",
            ("eslint", "sonarjs/cognitive-complexity"): "cognitive-complexity",
            ("complexipy", "cognitive-complexity"): "cognitive-complexity",
        }
    )
    for code in ("DOC101", "DOC102", "DOC103", "DOC104", "DOC105"):
        named[("pydoclint", code)] = "doc-signature-mismatch"
    for key, smell in named.items():
        assert index[key] == smell


def test_ast_grep_rules_are_indexed_by_smell_id() -> None:
    index = rule_index(load_catalogue(CATALOGUE, parse_config("[growth]\n")))
    assert index[("ast-grep", "smell-placeholder")] == "placeholder"
    assert index[("ast-grep", "smell-too-many-returns-bash")] == "too-many-returns"


def test_ruff_does_not_measure_returns_or_booleans() -> None:
    catalogue = load_catalogue(CATALOGUE, parse_config("[growth]\n"))
    for smell_id in ("too-many-returns", "complex-boolean"):
        assert {src.tool for src in catalogue[smell_id].sources} == {"ast-grep"}


def test_lizard_smells_cover_every_catalogue_language() -> None:
    catalogue = load_catalogue(CATALOGUE, parse_config("[growth]\n"))
    for smell_id in ("too-many-parameters", "deep-nesting", "file-complexity"):
        smell = catalogue[smell_id]
        assert set(smell.languages) == set(LANGUAGE_SUFFIXES)
        for src in smell.sources:
            if src.tool == "lizard":
                assert set(src.languages) == set(LANGUAGE_SUFFIXES)


def test_two_smells_claiming_one_rule_is_config_error() -> None:
    catalogue = load_catalogue(CATALOGUE, parse_config("[growth]\n"))
    clone = replace(catalogue["placeholder"], id="placeholder2")
    catalogue["placeholder2"] = clone
    with pytest.raises(ConfigError, match="claimed by both"):
        rule_index(catalogue)


def test_dropped_todo_rules_are_not_indexed() -> None:
    index = rule_index(load_catalogue(CATALOGUE, parse_config("[growth]\n")))
    assert ("ruff", "FIX001") not in index
    assert ("ruff", "FIX002") not in index
    assert ("eslint", "no-warning-comments") not in index


KINDS_BY_SMELL = {
    "comment": {
        "hedging-comment",
        "narrating-comment",
        "changelog-comment",
        "commented-out-code",
        "todo-without-owner",
        "suppression",
    },
    "naming": {"numbered-name", "vague-name"},
    "test": {"skipped-test", "test-without-assertion"},
    "code": {
        "swallowed-exception",
        "or-true",
        "placeholder",
        "doc-signature-mismatch",
        "perf",
        "furb",
        "async",
    },
    "function": set(FUNCTION_SMELLS),
}


def test_every_smell_has_its_kind() -> None:
    catalogue = load_catalogue(CATALOGUE, parse_config("[growth]\n"))
    assert {
        kind: {smell.id for smell in catalogue.values() if smell.kind == kind}
        for kind in KINDS_BY_SMELL
    } == KINDS_BY_SMELL


def test_bad_or_missing_kind_is_config_error(tmp_path: Path) -> None:
    text = CATALOGUE.read_text()
    bad = tmp_path / "bad.toml"
    bad.write_text(text.replace('kind = "code"', 'kind = "odd"', 1))
    with pytest.raises(ConfigError, match="kind must be one of"):
        load_catalogue(bad, parse_config("[growth]\n"))
    bad.write_text(text.replace('kind = "code"\n', "", 1))
    with pytest.raises(ConfigError, match="missing kind"):
        load_catalogue(bad, parse_config("[growth]\n"))


def test_only_placeholder_and_test_smells_differ_from_kind_on_tests() -> None:
    catalogue = load_catalogue(CATALOGUE, parse_config("[growth]\n"))
    skipped = {smell.id for smell in catalogue.values() if not smell.in_tests}
    assert skipped == KINDS_BY_SMELL["comment"] | KINDS_BY_SMELL["naming"] | {
        "placeholder"
    }


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ('kind = "code"\nin_tests = true\n', "in_tests may only be false"),
        ('kind = "comment"\nin_tests = false\n', "in_tests is fixed by kind"),
        ('kind = "test"\nin_tests = false\n', "in_tests is fixed by kind"),
    ],
)
def test_bad_in_tests_is_config_error(tmp_path: Path, field: str, message: str) -> None:
    kind = field.split("\n", 1)[0] + "\n"
    text = CATALOGUE.read_text()
    assert kind in text
    bad = tmp_path / "bad.toml"
    bad.write_text(text.replace(kind, field, 1))
    with pytest.raises(ConfigError, match=message):
        load_catalogue(bad, parse_config("[growth]\n"))


def test_every_tool_has_a_producer_and_producers_split_languages() -> None:
    """``combine_smells`` sums producers per identity. That counts a place once
    only if no two producers of one smell read the same language."""
    catalogue = load_catalogue(CATALOGUE, parse_config("[growth]\n"))
    for smell in catalogue.values():
        assert not smell.id.endswith(FULL_SUFFIX), smell.id
        seen: dict[str, str] = {}
        for source in smell.sources:
            producer = PRODUCER_OF_TOOL.get(source.tool)
            assert producer is not None, (smell.id, source.tool)
            for language in source.languages:
                owner = seen.setdefault(language, producer)
                assert owner == producer, (smell.id, language, owner, producer)


def test_every_pack_rule_language_is_in_its_claiming_source() -> None:
    """A Python ast-grep rule for a smell ruff already reads would count each
    place twice, so each rule's language must be one its source lists."""
    catalogue = load_catalogue(CATALOGUE, parse_config("[growth]\n"))
    claims = {
        rule: source.languages
        for smell in catalogue.values()
        for source in smell.sources
        if source.tool == "ast-grep"
        for rule in source.rules
    }
    checked = 0
    for path in sorted((RULES / "ast-grep" / "rules").rglob("*.yml")):
        for document in path.read_text(encoding="utf-8").split("\n---"):
            rule = re.search(r"^id: (\S+)$", document, re.MULTILINE)
            language = re.search(r"^language: (\S+)$", document, re.MULTILINE)
            if rule is None or language is None:
                continue
            name = language.group(1).lower()
            name = "typescript" if name == "tsx" else name
            assert name in claims[rule.group(1)], (path.name, rule.group(1), name)
            checked += 1
    assert checked >= 80
