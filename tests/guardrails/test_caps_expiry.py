"""Tests for exception/accepted caps, batch acceptance review, and mandatory expiry."""

from __future__ import annotations

import datetime
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import (
    BASELINE_PATH,
    Baseline,
    BaselineError,
    Entry,
    load_baseline,
    parse_baseline,
    save_baseline,
)
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.config.model import ImportException
from agent_practice_sprawl.guardrails import (
    AcceptCheck,
    GuardrailError,
    resolve_expiry,
    validate_accept,
)
from agent_practice_sprawl.guardrails.expiry import expiry_findings
from agent_practice_sprawl.guardrails.limits import cap_findings
from agent_practice_sprawl.names import APPROVAL_CONTEXT_ENV
from agent_practice_sprawl.ratchet.carry import follow_moves
from agent_practice_sprawl.ratchet.seeding import seed_baseline
from agent_practice_sprawl.ratchet.update import improve
from agent_practice_sprawl.readers.graph import GRAPH_RULE
from agent_practice_sprawl.records import Measurement
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

type GitRepo = Callable[[dict[str, str]], Path]

TODAY = datetime.date(2026, 12, 11)
VALID_EXP = datetime.date(2027, 3, 11)
REASON = "kept during temporary boundary migration work"


def test_guardrails_config_defaults_and_validation() -> None:
    cfg = parse_config("[growth]\n")
    assert cfg.guardrails.max_exceptions == 20
    assert cfg.guardrails.max_accepted == 20
    assert cfg.guardrails.max_batch_accept == 5
    assert cfg.guardrails.default_expiry_days == 90
    assert cfg.guardrails.max_expiry_days == 90

    custom = parse_config(
        "[guardrails]\nmax_exceptions = 3\nmax_accepted = 4\n"
        "max_batch_accept = 2\ndefault_expiry_days = 30\nmax_expiry_days = 60\n"
    )
    assert (
        custom.guardrails.max_exceptions,
        custom.guardrails.max_accepted,
        custom.guardrails.max_batch_accept,
        custom.guardrails.default_expiry_days,
        custom.guardrails.max_expiry_days,
    ) == (3, 4, 2, 30, 60)

    with pytest.raises(ConfigError, match="unknown key"):
        _ = parse_config("[guardrails]\nfoo = 1\n")
    with pytest.raises(ConfigError, match="0 or more"):
        _ = parse_config("[guardrails]\nmax_exceptions = -1\n")
    with pytest.raises(ConfigError, match="1 or more"):
        _ = parse_config("[guardrails]\nmax_batch_accept = 0\n")
    with pytest.raises(ConfigError, match="must not exceed max_expiry_days"):
        _ = parse_config(
            "[guardrails]\ndefault_expiry_days = 100\nmax_expiry_days = 60\n"
        )


def test_exception_expires_parsing_and_order_validation() -> None:
    cfg = parse_config(
        '[growth]\n[[exception]]\nedge = "a -> b : b.py"\n'
        f'reason = "{REASON}"\nsince = 2026-12-01\nexpires = 2027-03-01\n'
    )
    assert cfg.exceptions == (
        ImportException(
            "a -> b : b.py",
            REASON,
            datetime.date(2026, 12, 1),
            datetime.date(2027, 3, 1),
        ),
    )
    with pytest.raises(ConfigError, match="must be on or after since"):
        _ = parse_config(
            '[growth]\n[[exception]]\nedge = "a -> b : b.py"\n'
            f'reason = "{REASON}"\nsince = 2026-12-01\nexpires = 2026-11-30\n'
        )
    with pytest.raises(ConfigError, match="YYYY-MM-DD"):
        _ = parse_config(
            '[growth]\n[[exception]]\nedge = "a -> b : b.py"\n'
            f'reason = "{REASON}"\nsince = 2026-12-01\nexpires = "next-week"\n'
        )


def test_baseline_expires_roundtrip_validation_and_preservation(tmp_path: Path) -> None:
    b = Baseline(
        sections={
            "functions": {
                "a.py::f": Entry(18, REASON, "2026-12-11", "2027-03-11"),
            },
            "edges": {
                "x -> y : y.py": Entry(1, REASON, "2026-12-11", "2027-03-11"),
            },
        },
        graph_rule=0,
    )
    save_baseline(tmp_path, b)
    loaded = load_baseline(tmp_path)
    assert loaded.sections["functions"]["a.py::f"].expires == "2027-03-11"

    m = Measurement(
        module_lines={},
        counts={"functions": {"a.py::f": 17}, "edges": {"x -> y : y.py": 1}},
        extra={},
        large_files={},
        unavailable={},
        sections_by_source={"lizard": ["functions"], "graph": ["edges"]},
    )
    assert improve(loaded, m).sections["functions"]["a.py::f"].expires == "2027-03-11"
    m_moved = replace(
        m, counts={"functions": {"b.py::f": 17}, "edges": {"x -> y : y.py": 1}}
    )
    moved = follow_moves(loaded, m_moved, {"a.py": "b.py"})
    assert moved.sections["functions"]["b.py::f"].expires == "2027-03-11"
    reseeded, _ = seed_baseline(loaded, m, parse_config("[growth]\n"))
    assert reseeded.graph_rule == GRAPH_RULE
    assert reseeded.sections["edges"]["x -> y : y.py"].expires == "2027-03-11"

    bad = (
        (tmp_path / BASELINE_PATH)
        .read_text(encoding="utf-8")
        .replace("2027-03-11", "not-a-date")
    )
    with pytest.raises(BaselineError, match="YYYY-MM-DD"):
        _ = parse_baseline(bad)


def test_exception_and_accepted_caps_do_not_double_count() -> None:
    cfg = parse_config(
        "[growth]\nmode = 'enforce'\n[guardrails]\nmax_exceptions = 2\nmax_accepted = 1\n"
    )
    excs = tuple(
        ImportException(f"a -> b : f{i}.py", REASON, TODAY, VALID_EXP) for i in range(3)
    )
    cfg_over = replace(cfg, exceptions=excs)
    b = Baseline(
        sections={
            "exceptions": {
                f"a -> b : f{i}.py": Entry(1, REASON, TODAY.isoformat())
                for i in range(3)
            },
            "functions": {
                "a.py::f": Entry(18, REASON, TODAY.isoformat(), VALID_EXP.isoformat()),
            },
        }
    )
    findings = cap_findings(cfg_over, b)
    assert [(f.kind, f.severity) for f in findings] == [("exception-cap", "fail")]

    # Adding a second non-exception accepted regression exceeds max_accepted = 1.
    b.sections["functions"]["a.py::g"] = Entry(
        19, REASON, TODAY.isoformat(), VALID_EXP.isoformat()
    )
    findings2 = cap_findings(replace(cfg, exceptions=excs[:2]), b)
    assert [(f.kind, f.severity) for f in findings2] == [("accepted-cap", "fail")]


def test_mandatory_expiry_observe_warns_and_enforce_fails_migration() -> None:
    exc_missing = ImportException("a -> b : b.py", REASON, TODAY, None)
    b = Baseline(
        sections={
            "exceptions": {"a -> b : b.py": Entry(1, REASON, TODAY.isoformat())},
            "functions": {"a.py::f": Entry(18, REASON, TODAY.isoformat(), None)},
        }
    )
    obs = replace(
        parse_config('[growth]\nmode = "observe"\n'), exceptions=(exc_missing,)
    )
    obs_findings = expiry_findings(obs, b, TODAY)
    assert {(f.kind, f.identity, f.severity) for f in obs_findings} == {
        ("exception-expiry", "a -> b : b.py", "warn"),
        ("accepted-expiry", "functions/a.py::f", "warn"),
    }

    enf = replace(
        parse_config('[growth]\nmode = "enforce"\n'), exceptions=(exc_missing,)
    )
    enf_findings = expiry_findings(enf, b, TODAY)
    assert {(f.kind, f.identity, f.severity) for f in enf_findings} == {
        ("exception-expiry", "a -> b : b.py", "fail"),
        ("accepted-expiry", "functions/a.py::f", "fail"),
    }
    assert all("migration required" in f.detail for f in enf_findings)


@pytest.mark.parametrize(
    ("expires", "expect_fail"),
    [
        (TODAY, False),
        (TODAY - datetime.timedelta(days=1), True),
        (TODAY + datetime.timedelta(days=90), False),
        (TODAY + datetime.timedelta(days=91), True),
    ],
)
def test_expiry_date_and_max_lifetime_boundaries(
    expires: datetime.date, expect_fail: bool
) -> None:
    cfg = replace(
        parse_config('[growth]\nmode = "enforce"\n'),
        exceptions=(
            ImportException(
                "a -> b : b.py", REASON, datetime.date(2026, 12, 1), expires
            ),
        ),
    )
    b = Baseline(
        sections={
            "functions": {
                "a.py::f": Entry(18, REASON, TODAY.isoformat(), expires.isoformat())
            }
        }
    )
    found = expiry_findings(cfg, b, TODAY)
    if expect_fail:
        assert {(f.kind, f.severity) for f in found} == {
            ("exception-expiry", "fail"),
            ("accepted-expiry", "fail"),
        }
    else:
        assert found == []


def test_validate_accept_blocks_silent_wildcard_batch_and_over_batch_cap() -> None:
    cfg = parse_config(
        '[growth]\nmode = "enforce"\n[guardrails]\nmax_exceptions = 10\nmax_accepted = 10\nmax_batch_accept = 2\n'
    )
    excs = tuple(
        ImportException(f"a -> b : f{i}.py", REASON, TODAY, VALID_EXP) for i in range(4)
    )
    cfg = replace(cfg, exceptions=excs)
    b = Baseline(sections={})

    # Wildcard batch of 2 without --allow-batch is refused.
    with pytest.raises(GuardrailError, match="refusing silent batch acceptance"):
        _ = validate_accept(
            cfg,
            b,
            AcceptCheck(
                "exceptions",
                (),
                ["a -> b : f0.py", "a -> b : f1.py"],
                None,
                None,
                TODAY,
            ),
            {},
        )
    # Wrong --allow-batch count is refused.
    with pytest.raises(GuardrailError, match="refusing silent batch acceptance"):
        _ = validate_accept(
            cfg,
            b,
            AcceptCheck(
                "exceptions", (), ["a -> b : f0.py", "a -> b : f1.py"], 1, None, TODAY
            ),
            {},
        )
    # Exact --allow-batch 2 within max_batch_accept=2 succeeds.
    assert (
        validate_accept(
            cfg,
            b,
            AcceptCheck(
                "exceptions", (), ["a -> b : f0.py", "a -> b : f1.py"], 2, None, TODAY
            ),
            {},
        )
        is None
    )
    # Batch of 3 (> max_batch_accept=2) requires batch-accept grant even with explicit identities.
    three = [f"a -> b : f{i}.py" for i in range(3)]
    with pytest.raises(GuardrailError, match="max_batch_accept"):
        _ = validate_accept(
            cfg, b, AcceptCheck("exceptions", three, three, None, None, TODAY), {}
        )
    assert (
        validate_accept(
            cfg,
            b,
            AcceptCheck("exceptions", three, three, None, None, TODAY),
            {"batch-accept:exceptions": "ap-lead"},
        )
        is None
    )


def test_validate_accept_enforces_expiry_and_total_caps() -> None:
    cfg = parse_config(
        '[growth]\nmode = "enforce"\n[guardrails]\nmax_accepted = 1\ndefault_expiry_days = 45\nmax_expiry_days = 60\n'
    )
    b = Baseline(sections={})
    # Default expiry applied when omitted.
    assert resolve_expiry(cfg, TODAY, None) == TODAY + datetime.timedelta(days=45)
    exp = validate_accept(
        cfg,
        b,
        AcceptCheck("functions", ["a.py::f"], ["a.py::f"], None, None, TODAY),
        {},
    )
    assert exp == TODAY + datetime.timedelta(days=45)
    # Past or too-far expiry refused.
    with pytest.raises(GuardrailError, match="on or after today"):
        _ = validate_accept(
            cfg,
            b,
            AcceptCheck(
                "functions", ["a.py::f"], ["a.py::f"], None, "2026-12-01", TODAY
            ),
            {},
        )
    with pytest.raises(GuardrailError, match="max_expiry_days"):
        _ = validate_accept(
            cfg,
            b,
            AcceptCheck(
                "functions", ["a.py::f"], ["a.py::f"], None, "2027-06-01", TODAY
            ),
            {},
        )
    # Exceeding max_accepted refused.
    b_full = Baseline(
        sections={
            "functions": {
                "a.py::old": Entry(16, REASON, TODAY.isoformat(), VALID_EXP.isoformat())
            }
        }
    )
    with pytest.raises(GuardrailError, match="max_accepted"):
        _ = validate_accept(
            cfg,
            b_full,
            AcceptCheck("functions", ["a.py::f"], ["a.py::f"], None, None, TODAY),
            {},
        )


def test_cli_accept_writes_default_and_explicit_expires(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = git_repo(
        {
            "AGENTS.md": "# a\n",
            "src/a.py": "x = 1\n",
            "agent-practice-sprawl.toml": (
                '[growth]\nmode = "enforce"\n'
                "[guardrails]\ndefault_expiry_days = 30\nmax_expiry_days = 90\n"
            ),
        }
    )
    lizard = tmp_path / "lizard.csv"
    lizard.write_text(
        '10,20,50,1,10,"f@1-10@src/a.py","src/a.py","f","f(x)",1,10\n', encoding="utf-8"
    )
    fake = tmp_path / "fake.py"
    fake.write_text(
        f"#!/usr/bin/env python3\nimport pathlib, sys\nsys.stdout.write(pathlib.Path({str(lizard)!r}).read_text())\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", str(fake))
    for name in ("JSCPD", "GRIMP", "DEPCRUISE", "RUFF", "PYDOCLINT", "COMPLEXIPY"):
        monkeypatch.setenv(f"AGENT_PRACTICE_SPRAWL_{name}", "/nonexistent")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", "true")
    monkeypatch.delenv(APPROVAL_CONTEXT_ENV, raising=False)

    exp_str = (datetime.date.today() + datetime.timedelta(days=45)).isoformat()
    code = main(
        [
            "accept",
            "functions",
            "src/a.py::f",
            "--reason",
            "temporary complexity kept while refactoring parser",
            "--expires",
            exp_str,
            "--root",
            str(root),
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert f"expires {exp_str}" in out
    assert load_baseline(root).sections["functions"]["src/a.py::f"].expires == exp_str


def test_unapproved_max_expiry_above_90_stays_capped_until_granted() -> None:
    cfg = parse_config(
        '[growth]\nmode = "enforce"\n[guardrails]\ndefault_expiry_days = 100\nmax_expiry_days = 120\n'
    )
    day_100, b = TODAY + datetime.timedelta(days=100), Baseline(sections={})
    req = AcceptCheck(
        "functions", ["a.py::f"], ["a.py::f"], None, day_100.isoformat(), TODAY
    )
    with pytest.raises(GuardrailError, match="hard limit"):
        _ = resolve_expiry(cfg, TODAY, None)
    with pytest.raises(GuardrailError, match="hard limit"):
        _ = validate_accept(cfg, b, req, {})
    grant = {"limit-weakening:guardrails.max_expiry_days": "owner"}
    assert validate_accept(cfg, b, req, grant) == day_100
    cfg_exc = replace(
        cfg, exceptions=(ImportException("a -> b : b.py", REASON, TODAY, day_100),)
    )
    exc_req = AcceptCheck(
        "exceptions", ["a -> b : b.py"], ["a -> b : b.py"], None, None, TODAY
    )
    with pytest.raises(GuardrailError, match="exceeds max_expiry_days"):
        _ = validate_accept(replace(cfg_exc, mode="observe"), b, exc_req, {})
    assert validate_accept(cfg_exc, b, exc_req, grant) is None
    assert [f.kind for f in expiry_findings(cfg_exc, b, TODAY)] == ["exception-expiry"]
    assert expiry_findings(cfg_exc, b, TODAY, approved=True) == []
