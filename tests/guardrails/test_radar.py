"""Tests for the expiring-exception window and the near-ceiling radar."""

from __future__ import annotations

import datetime as dt
import json
import subprocess
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline, Entry, save_baseline
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.guardrails import radar
from agent_practice_sprawl.readers.graph import GRAPH_RULE
from agent_practice_sprawl.records import Measurement
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from agent_practice_sprawl.config import Config

type GitRepo = Callable[[dict[str, str]], Path]
DAY = dt.date(2026, 12, 11)
WHY = "short reason for this test"
EDGE = "client -> core : core/value.py"
SOON, FAR, PAST = (DAY + dt.timedelta(days=n) for n in (10, 40, -1))


def _cfg(extra: str = "", *, python_ceiling: int = 10) -> Config:
    return parse_config(
        '[growth]\nmode = "enforce"\n[hard_limits]\nhard_max_module_lines = 100\n'
        f"[hard_limits.languages.python]\nhard_max_module_lines = {python_ceiling}\n"
        '[[module]]\nname = "py"\npaths = ["py/**"]\nbudget_lines = 500\n'
        'reason = "python module under the ceiling"\n'
        '[[module]]\nname = "plain"\npaths = ["plain/**"]\nbudget_lines = 500\n'
        'reason = "plain module under the ceiling"\n' + extra
    )


def _base() -> Baseline:
    day = DAY.isoformat()

    def ent(when: dt.date | None) -> Entry:
        stamp = None if when is None else when.isoformat()
        return Entry(1, WHY, day, stamp)

    return Baseline(
        sections={
            "functions": {"src/a.py::f": ent(SOON)},
            "clones": {"later": ent(FAR), "gone": ent(PAST), "open": ent(None)},
            "exceptions": {EDGE: ent(SOON)},
        },
        graph_rule=GRAPH_RULE,
    )


def _exc(edge: str, expires: dt.date, since: dt.date | None = None) -> str:
    start = (since or DAY).isoformat()
    return (
        f'[[exception]]\nedge = "{edge}"\nreason = "{WHY}"\n'
        f"since = {start}\nexpires = {expires.isoformat()}\n"
    )


def test_window_parsing_config_and_override() -> None:
    assert radar.parse_within("14d") == radar.parse_within("14") == 14
    assert radar.parse_within("OFF") is None
    assert radar.parse_within("0d") is None
    with pytest.raises(radar.RadarError, match="14d"):
        _ = radar.parse_within("14 days")
    with pytest.raises(radar.RadarError, match="14d"):
        _ = radar.parse_within("9" * 10_000)
    bare = parse_config("[growth]\n")
    assert bare.guardrails.expiring_within_days is None
    assert radar.choose_window(None, bare, None) is None
    assert radar.choose_window(None, bare, 14) == 14
    assert radar.choose_window("7d", bare, 14) == 7
    assert radar.choose_window("off", bare, 14) is None
    configured = parse_config("[guardrails]\nexpiring_within_days = 14\n")
    assert radar.choose_window(None, configured, None) == 14
    assert radar.choose_window("off", configured, None) is None
    disabled = parse_config("[guardrails]\nexpiring_within_days = 0\n")
    assert radar.choose_window(None, disabled, 14) is None
    with pytest.raises(ConfigError, match="0 or more"):
        _ = parse_config("[guardrails]\nexpiring_within_days = -1\n")


def test_expiring_and_near_ceiling_boundaries() -> None:
    boundary = DAY + dt.timedelta(days=14)
    cfg = _cfg(
        _exc(EDGE, SOON)
        + _exc("old -> new : new.py", FAR)
        + _exc("past -> now : now.py", PAST, PAST)
        + _exc("limit -> now : now.py", boundary)
    )
    hits = radar.expiring_hits(cfg, _base(), DAY, 14)
    assert {(hit.kind, hit.identity, hit.days_left) for hit in hits} == {
        ("exception-expiring", EDGE, 10),
        ("exception-expiring", "limit -> now : now.py", 14),
        ("accepted-expiring", "functions/src/a.py::f", 10),
    }
    assert radar.expiring_hits(cfg, _base(), DAY, None) == ()
    last = radar.expiring_hits(_cfg(_exc(EDGE, SOON)), _base(), SOON, 0)
    pairs = [(hit.kind, hit.days_left) for hit in last]
    assert pairs == [("exception-expiring", 0), ("accepted-expiring", 0)]
    counted = {"py": 9, "plain": 9, "tests": 100, "missing": 100}
    assert radar.near_ceiling_hits(cfg, counted, {"py": [".py"]}) == ()
    just_above = radar.near_ceiling_hits(
        _cfg(python_ceiling=11), {"py": 10}, {"py": [".py"]}
    )
    hit = just_above[0]
    assert (hit.identity, hit.lines, hit.ceiling) == ("py", 10, 11)
    assert hit.ratio_pct == pytest.approx(1000 / 11)
    assert f"{1000 / 11}%" in hit.detail
    over = radar.near_ceiling_hits(cfg, {"py": 11}, {"py": [".py"]})
    assert over[0].ratio_pct == 110
    assert "python" in over[0].detail
    src, exts = {"py": 10}, {"py": [".py"]}
    measured = Measurement(
        src, {}, {}, {}, {}, {}, module_source_lines=src, module_source_exts=exts
    )
    assert radar.radar_findings(cfg, _base(), DAY, None, measured, near=False) == []
    loud = radar.radar_findings(cfg, _base(), DAY, 14, measured, near=True)
    kinds = {item.kind for item in loud}
    assert kinds == {"exception-expiring", "accepted-expiring", "near-ceiling"}
    assert {item.severity for item in loud} == {"warn"}


def _repo(git_repo: GitRepo, today: dt.date) -> Path:
    soon = (today + dt.timedelta(days=10)).isoformat()
    start = today.isoformat()
    toml = (
        '[growth]\nmode = "enforce"\n[hard_limits]\nhard_max_module_lines = 10\n'
        '[[module]]\nname = "py"\npaths = ["py/**"]\nbudget_lines = 500\n'
        'reason = "sample module under a tight hard ceiling"\n'
        f'[[exception]]\nedge = "{EDGE}"\nreason = "{WHY}"\n'
        f"since = {start}\nexpires = {soon}\n"
    )
    root = git_repo(
        {"py/mod.py": "value = 1\n" * 10, "agent-practice-sprawl.toml": toml}
    )
    accepted = {"exceptions": {EDGE: Entry(1, WHY, start, soon)}}
    save_baseline(root, Baseline(sections=accepted, graph_rule=GRAPH_RULE))
    for args in (["git", "add", "-A"], ["git", "commit", "-q", "-m", "base"]):
        subprocess.run(args, cwd=root, check=True, capture_output=True)
    return root


def _out(capsys: pytest.CaptureFixture[str], args: list[str]) -> tuple[int, str]:
    return main(args), capsys.readouterr().out


def test_check_json_and_radar_summary(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _repo(git_repo, dt.date.today())
    for name in ("JSCPD", "GRIMP", "DEPCRUISE", "ASTGREP"):
        monkeypatch.setenv(f"AGENT_PRACTICE_SPRAWL_{name}", "true")
    base = ["check", "--root", str(root), "--no-update", "--format", "json"]
    code, raw = _out(capsys, base)
    off = json.loads(raw)
    assert code == 0
    assert set(off) == {"findings", "measurement"}
    assert "exception-expiring" not in {item["kind"] for item in off["findings"]}
    code, raw = _out(capsys, [*base, "--expiring-within", "14d"])
    assert code == 0
    found = json.loads(raw)["findings"]
    assert {"exception-expiring", "near-ceiling"} <= {item["kind"] for item in found}
    monkeypatch.setenv("GIT_DIR", str(root.parent / "missing-git-directory"))
    monkeypatch.setenv("GIT_COMMON_DIR", str(root.parent / "missing-common-directory"))
    missing = root.parent / "missing-radar-repo"
    code, raw = _out(capsys, ["radar", "--format", "json", str(root), str(missing)])
    report = json.loads(raw)
    assert code == 1
    summary = {"errors": 1, "expiring": 1, "near_ceiling": 1, "repos": 2}
    assert report["summary"] == summary
    seen = report["repos"][0]
    assert seen["window_days"] == 14
    assert [item["identity"] for item in seen["expiring"]] == [EDGE]
    assert seen["near_ceiling"][0]["identity"] == "py"
    assert report["repos"][1]["error"]
    code, text = _out(capsys, ["radar", "--expiring-within", "off", str(root)])
    assert code == 0
    assert "exception-expiring" not in text
    assert "WARN near-ceiling py:" in text
    assert text.endswith("summary repos 1 expiring 0 near-ceiling 1 errors 0\n")
