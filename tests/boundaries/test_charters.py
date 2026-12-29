"""Tests for the boundary charter fields and the charter findings."""

from __future__ import annotations

from datetime import date

import pytest
from agent_practice_sprawl.boundaries.charters import (
    charter_findings,
    exception_applies,
)
from agent_practice_sprawl.config import Exception_, parse_config
from agent_practice_sprawl.sidecar import ConfigError

FILES = ("src/a/one.py", "src/b/two.py", "src/c/three.py")


def module(name: str, extra: str = "") -> str:
    return (
        f'[[module]]\nname = "{name}"\npaths = ["src/{name}/**"]\n'
        f'budget_lines = 100\nreason = "r"\nowns = "The {name} job."\n{extra}'
    )


def config(*modules: str, layers: str = "") -> str:
    return "[growth]\n" + layers + "".join(modules)


EXCEPTION = (
    'exceptions = [{{ import = "{target}", '
    'reason = "settings move into core in plan X", expires = 2027-02-01{tail} }}]\n'
)


def test_new_keys_parse() -> None:
    cfg = parse_config(
        config(
            module(
                "a",
                'may_import = ["b"]\npublic = ["src/a/__init__.py"]\n'
                'external = ["pypdf"]\nlayer = "domain"\n'
                + EXCEPTION.format(target="b.settings", tail=""),
            ),
            module("b"),
            layers='[layers]\norder = ["app", "domain", "core"]\n',
        )
    )
    a, b = cfg.modules
    assert a.may_import == ("b",)
    assert a.public == ("src/a/__init__.py",)
    assert a.external == ("pypdf",)
    assert a.layer == "domain"
    assert a.exceptions == (
        Exception_("b.settings", "settings move into core in plan X", date(2027, 2, 1)),
    )
    assert cfg.layers == ("app", "domain", "core")
    assert (b.may_import, b.public, b.external, b.layer, b.exceptions) == (
        None,
        None,
        None,
        None,
        (),
    )


@pytest.mark.parametrize(
    ("reason", "expires", "complaint"),
    [
        ("too short", "2027-02-01", "5 words"),
        ("this reason has five words", '"2027-2-1"', "YYYY-MM-DD"),
        ("this reason has five words", '"soon"', "YYYY-MM-DD"),
        ("this reason has five words", "2027-02-01T10:00:00", "YYYY-MM-DD"),
        ("this reason has five words", "20270201", "YYYY-MM-DD"),
    ],
)
def test_exception_needs_reason_of_five_words_and_iso_date(
    reason: str, expires: str, complaint: str
) -> None:
    entry = (
        f'exceptions = [{{ import = "b", reason = "{reason}", expires = {expires} }}]\n'
    )
    with pytest.raises(ConfigError, match=rf"\[\[module\]\] a\b.*{complaint}"):
        parse_config(config(module("a", entry), module("b")))


def test_exception_expires_may_be_a_quoted_iso_date() -> None:
    entry = EXCEPTION.format(target="b", tail="").replace("2027-02-01", '"2027-02-01"')
    (a, _) = parse_config(config(module("a", entry), module("b"))).modules
    assert a.exceptions[0].expires == date(2027, 2, 1)


def test_exception_rejects_unknown_key_and_missing_import() -> None:
    unknown = EXCEPTION.format(target="b", tail=', since = "x"')
    with pytest.raises(ConfigError, match=r"\[\[module\]\] a\b.*since"):
        parse_config(config(module("a", unknown)))
    missing = (
        'exceptions = [{ reason = "one two three four five", expires = 2027-02-01 }]\n'
    )
    with pytest.raises(ConfigError, match=r"\[\[module\]\] a\b.*import"):
        parse_config(config(module("a", missing)))


@pytest.mark.parametrize(
    "target",
    [
        "app.settings",
        "src/web/api/client.ts",
        "crate::store::db",
        "@scope/pkg",
        "pypdf",
    ],
)
def test_exception_import_forms_per_language(target: str) -> None:
    (a,) = parse_config(
        config(module("a", EXCEPTION.format(target=target, tail="")))
    ).modules
    assert a.exceptions[0].import_ == target
    assert a.exceptions[0].from_ is None
    assert exception_applies(a.exceptions[0], "src/a/anything.py")


def test_exception_from_glob_narrows_to_matching_files() -> None:
    entry = EXCEPTION.format(target="b.settings", tail=', from = "src/a/cli/**"')
    (a,) = parse_config(config(module("a", entry))).modules
    (exc,) = a.exceptions
    assert exc.from_ == "src/a/cli/**"
    assert exception_applies(exc, "src/a/cli/main.py")
    assert not exception_applies(exc, "src/a/core.py")


@pytest.mark.parametrize(
    "target", ["", "  ", "/etc/x.ts", "../b/x.ts", "crate:", "a b"]
)
def test_exception_import_rejects_malformed_targets(target: str) -> None:
    with pytest.raises(ConfigError, match=r"\[\[module\]\] a\b.*import"):
        parse_config(config(module("a", EXCEPTION.format(target=target, tail=""))))


def test_unknown_layer_is_config_error() -> None:
    layers = '[layers]\norder = ["app", "core"]\n'
    with pytest.raises(ConfigError, match=r"\[\[module\]\] a\b.*'domain'"):
        parse_config(config(module("a", 'layer = "domain"\n'), layers=layers))
    with pytest.raises(ConfigError, match=r"\[\[module\]\] a\b.*layer"):
        parse_config(config(module("a", 'layer = "core"\n')))


def test_layers_table_rejects_unknown_keys_and_repeats() -> None:
    with pytest.raises(ConfigError, match=r"\[layers\].*top"):
        parse_config(config(layers='[layers]\norder = ["a"]\ntop = "a"\n'))
    with pytest.raises(ConfigError, match=r"\[layers\].*'a'"):
        parse_config(config(layers='[layers]\norder = ["a", "b", "a"]\n'))


def test_may_import_must_name_a_module() -> None:
    with pytest.raises(ConfigError, match=r"\[\[module\]\] a\b.*'ghost'"):
        parse_config(config(module("a", 'may_import = ["ghost"]\n')))


@pytest.mark.parametrize(
    "key", ["may_import", "public", "external", "layer", "exceptions"]
)
def test_new_keys_rejected_on_charterless_modules(key: str) -> None:
    value = '"x"' if key == "layer" else "[]"
    text = config(
        f'[[module]]\nname = "tests"\npaths = []\nbudget_lines = 0\nreason = "r"\n'
        f"{key} = {value}\n"
    )
    with pytest.raises(ConfigError, match="takes no charter"):
        parse_config(text)


def overlapping(a_extra: str = "", b_extra: str = "") -> str:
    b = module("b", b_extra).replace('paths = ["src/b/**"]', 'paths = ["src/*/two.py"]')
    return config(module("a", a_extra), b, module("c"))


def test_overlapping_paths_name_both_modules() -> None:
    cfg = parse_config(overlapping('may_import = ["b"]\n'))
    files = (*FILES, "src/a/two.py", "src/c/two.py")
    findings = charter_findings(cfg, files)
    (finding,) = [f for f in findings if f.identity.startswith("overlap")]
    assert finding.kind == "charter-mismatch"
    assert finding.identity == "overlap a, b"
    assert finding.severity == "fail"
    assert "1 file, such as src/a/two.py," in finding.detail
    assert '"The a job."' in finding.detail
    assert "ask the accountable overseer to change the charter" in finding.detail


def test_overlap_without_boundary_keys_is_first_match() -> None:
    cfg = parse_config(overlapping())
    assert charter_findings(cfg, (*FILES, "src/a/two.py")) == []


def _outer(name: str) -> str:
    return module(name).replace(f'"src/{name}/**"', '"src/**"')


@pytest.mark.parametrize(
    ("order", "found"),
    [(("a", "all"), []), (("all", "a"), ["overlap all, a"]), (("tests", "a"), [])],
)
def test_overlap_allows_more_specific_first_and_skips_charterless(
    order: tuple[str, str], found: list[str]
) -> None:
    """Ruling 13: init's nested layout, first match decides, is not an overlap."""
    texts = {"a": module("a", "may_import = []\n"), "all": _outer("all")}
    texts["tests"] = _outer("tests").replace('owns = "The tests job."\n', "")
    cfg = parse_config(config(*(texts[name] for name in order)))
    overlaps = [
        f.identity for f in charter_findings(cfg, FILES) if "overlap" in f.identity
    ]
    assert overlaps == found


def test_overlapping_tests_globs_are_not_judged() -> None:
    a = module("a", 'external = []\ntests = ["tests/**"]\n')
    b = module("b", 'external = []\ntests = ["tests/test_b.py"]\n')
    cfg = parse_config(config(a, b))
    assert charter_findings(cfg, (*FILES, "tests/test_b.py")) == []


def test_consumers_must_mirror_may_import() -> None:
    cfg = parse_config(
        config(
            module("a", 'may_import = ["b"]\n'),
            module("b", 'consumers = ["c"]\n'),
            module("c", 'may_import = ["b"]\n'),
        )
    )
    (finding,) = charter_findings(cfg, FILES)
    assert finding.kind == "charter-mismatch"
    assert finding.identity == "a -> b"
    assert finding.severity == "warn"
    assert "a" in finding.detail
    assert "b" in finding.detail
    assert '"The b job."' in finding.detail
    assert "ask the accountable overseer to change the charter" in finding.detail


def test_consumer_without_may_import_entry_is_mismatch() -> None:
    cfg = parse_config(
        config(
            module("a", 'may_import = ["c"]\n'),
            module("b", 'consumers = ["a", "app"]\n'),
            module("c"),
        )
    )
    (finding,) = charter_findings(cfg, FILES)
    assert (finding.kind, finding.identity) == ("charter-mismatch", "a -> b")


def test_module_without_consumers_is_not_compared() -> None:
    cfg = parse_config(
        config(module("a", 'may_import = ["b"]\n'), module("b"), module("c"))
    )
    assert charter_findings(cfg, FILES) == []


def test_paths_matching_no_file_is_charter_empty() -> None:
    cfg = parse_config(
        config(
            module("a", 'external = ["pypdf"]\n'),
            module("ghost", 'public = ["src/ghost/__init__.py"]\n'),
        )
    )
    (finding,) = charter_findings(cfg, FILES)
    assert (finding.kind, finding.identity) == ("charter-empty", "ghost")
    assert '"The ghost job."' in finding.detail
    assert "src/ghost/**" in finding.detail


@pytest.mark.parametrize(
    ("source", "test", "empty"),
    [
        ("", "tests/a.py", False),
        ("", "tests/gone.py", True),
        ("src/gone", "tests/a.py", True),
    ],
)
def test_only_charters_use_tests_when_no_source_paths_are_declared(
    source: str, test: str, empty: bool
) -> None:
    text = module("a", f'tests = ["{test}"]\nexternal = []\n')
    paths = f'["{source}"]' if source else "[]"
    cfg = parse_config(config(text.replace('["src/a/**"]', paths)))
    findings = charter_findings(cfg, [*FILES, "tests/a.py"])
    assert [f.kind for f in findings] == (["charter-empty"] if empty else [])


def test_module_without_new_keys_gives_no_finding() -> None:
    cfg = parse_config(
        config(
            module("a", 'consumers = ["b"]\n'),
            module("b"),
            module("ghost", "consumers = []\ncapabilities = []\n"),
        )
    )
    assert charter_findings(cfg, FILES) == []


def test_section_severity_can_make_charter_findings_fail() -> None:
    text = config(module("ghost", "external = []\n"))
    text = text.replace(
        "[growth]\n", '[growth]\n[sections.charter-empty]\nseverity = "fail"\n'
    )
    (finding,) = charter_findings(parse_config(text), FILES)
    assert finding.severity == "fail"
