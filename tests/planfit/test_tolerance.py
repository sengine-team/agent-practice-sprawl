"""``[plans] reconcile_tolerance``: its default, its range, and raising it."""

from __future__ import annotations

import pytest
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.guardrails.config_diff import config_weakenings
from agent_practice_sprawl.sidecar import ConfigError

MODULE = (
    '[[module]]\nname = "app"\npaths = ["src/**"]\nbudget_lines = 10\nreason = "r"\n'
)


def test_default_is_a_quarter() -> None:
    assert parse_config(MODULE).reconcile_tolerance == 0.25


@pytest.mark.parametrize("value", ["0", "0.5", "1"])
def test_accepts_zero_to_one(value: str) -> None:
    cfg = parse_config(f"{MODULE}[plans]\nreconcile_tolerance = {value}\n")
    assert cfg.reconcile_tolerance == float(value)


@pytest.mark.parametrize("value", ["-0.1", "1.5", "true", '"0.2"'])
def test_rejects_values_outside_zero_to_one(value: str) -> None:
    with pytest.raises(ConfigError, match="reconcile_tolerance"):
        _ = parse_config(f"{MODULE}[plans]\nreconcile_tolerance = {value}\n")


def _weakenings(before: str, after: str) -> list[tuple[str, str, str]]:
    head_text = f"{MODULE}[plans]\nreconcile_tolerance = {before}\n"
    cur_text = f"{MODULE}[plans]\nreconcile_tolerance = {after}\n"
    found = config_weakenings(
        parse_config(head_text), parse_config(cur_text), head_text, cur_text
    )[0]
    return [(w.identity, w.before, w.after) for w in found]


def test_raising_is_a_weakening() -> None:
    assert _weakenings("0.25", "0.5") == [("plans.reconcile_tolerance", "0.25", "0.5")]


@pytest.mark.parametrize(("before", "after"), [("0.25", "0.25"), ("0.5", "0.1")])
def test_keeping_or_lowering_is_not_a_weakening(before: str, after: str) -> None:
    assert _weakenings(before, after) == []


def test_raising_from_the_default_is_a_weakening() -> None:
    cur_text = f"{MODULE}[plans]\nreconcile_tolerance = 0.3\n"
    found = config_weakenings(
        parse_config(MODULE), parse_config(cur_text), MODULE, cur_text
    )[0]
    assert [(w.identity, w.before, w.after) for w in found] == [
        ("plans.reconcile_tolerance", "0.25", "0.3")
    ]
