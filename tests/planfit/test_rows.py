"""Each planned figure against a measured one, on hand-written plan tables."""

from __future__ import annotations

from agent_practice_sprawl.planfit.rows import Measured, Row, compare, result

BUDGET = """## Complexity budget

| Item | Budget | Planned | Over by | Reason |
| --- | --- | --- | --- | --- |
| New modules or packages | 6 | {mods} | {over_mods} | r |
| New external services or daemons | 0 | 0 | 0 | r |
| New protocols or wire formats | 0 | 0 | 0 | r |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | r |
| New lines | 900 | {lines} | {over_lines} | r |
"""
IMPACT = """
## Sprawl budget impact

| Module | Planned new lines |
| --- | --- |
| `app` | 100 |
| Tests | 50 |
"""
CAPS = """
## Module budgets

| Module | Cap | Estimates | Grant |
| --- | --- | --- | --- |
| app | 200 | U1: 10 | none |
"""
APPROVAL = '\nOwner approved over-budget items: 2026-12-19: "fine by me"\n'
OVERSEER = '\nOverseer approved over-budget items: ovr: 2026-12-19: "ok"\n'
KNOWN = frozenset({"app", "tests"})


def _plan(lines: str = "800", over_lines: str = "0", mods: str = "1", over_mods: str = "0") -> str:  # fmt: skip
    return BUDGET.format(lines=lines, over_lines=over_lines, mods=mods, over_mods=over_mods)  # fmt: skip


def _measured(lines: int = 0, mods: tuple[str, ...] = (), net: int = 0, size: int = 0) -> Measured:  # fmt: skip
    return Measured(mods, lines, {"app": net}, {"app": size, "tests": 0})


def _row(rows: list[Row], item: str) -> Row:
    return next(row for row in rows if row.item == item)


def test_new_lines_under_at_and_over_the_tolerance() -> None:
    limit = 1000  # 800 x 1.25
    for measured, state in ((999, "ok"), (limit, "ok"), (limit + 1, "over")):
        row = _row(
            compare(_plan(), _measured(lines=measured), 0.25, KNOWN), "new lines"
        )
        assert (row.planned, row.limit, row.state) == (800, limit, state)


def test_new_modules_counts_names_with_no_tolerance() -> None:
    rows = compare(_plan(mods="1"), _measured(mods=("a", "b")), 0.25, KNOWN)
    row = _row(rows, "new modules or packages")
    assert (row.limit, row.measured, row.state, row.detail) == (1, 2, "over", "a, b")


def test_over_by_counts_only_with_an_approval_line() -> None:
    plan = _plan(lines="800", over_lines="200")
    unapproved = _row(compare(plan, _measured(lines=1100), 0.25, KNOWN), "new lines")
    approved = _row(compare(plan + APPROVAL, _measured(lines=1100), 0.25, KNOWN), "new lines")  # fmt: skip
    assert (unapproved.limit, unapproved.state) == (1000, "over")
    assert (approved.limit, approved.state) == (1000, "over")
    ok = _row(compare(plan + APPROVAL, _measured(lines=1000), 0.25, KNOWN), "new lines")
    assert ok.state == "ok"


def test_small_approved_over_by_never_lowers_the_limit() -> None:
    plan = _plan(lines="1000", over_lines="50") + APPROVAL
    row = _row(compare(plan, _measured(lines=1250), 0.25, KNOWN), "new lines")
    assert (row.limit, row.state) == (1250, "ok")


def test_overseer_approval_also_raises_the_limit() -> None:
    plan = _plan(mods="1", over_mods="1") + OVERSEER
    row = _row(compare(plan, _measured(mods=("a", "b")), 0.25, KNOWN), "new modules or packages")  # fmt: skip
    assert (row.limit, row.state) == (2, "ok")


def test_unreadable_over_by_is_not_zero() -> None:
    row = _row(compare(_plan(over_lines="ten"), _measured(), 0.25, KNOWN), "new lines")
    assert row.state == "unreadable"


def test_tolerance_product_is_not_cut_short() -> None:
    row = _row(
        compare(_plan(lines="100"), _measured(lines=115), 0.15, KNOWN), "new lines"
    )
    assert (row.limit, row.state) == (115, "ok")


def test_no_units_modules_makes_lines_unreadable() -> None:
    measured = Measured((), None, {"app": 0}, {"app": 0})
    rows = compare(_plan() + IMPACT, measured, 0.25, KNOWN)
    assert _row(rows, "new lines").state == "unreadable"
    assert _row(rows, "impact app").state == "unreadable"


def test_cap_for_unknown_module_is_unreadable() -> None:
    plan = _plan() + CAPS.replace("| app |", "| ghost |")
    assert (
        _row(compare(plan, _measured(), 0.25, KNOWN), "module cap ghost").state
        == "unreadable"
    )


def test_missing_figure_is_unreadable_not_zero() -> None:
    rows = compare(_plan(lines="lots"), _measured(lines=5), 0.25, KNOWN)
    row = _row(rows, "new lines")
    assert (row.planned, row.state) == (None, "unreadable")
    assert result(rows) == "unreadable"


def test_missing_budget_table_is_unreadable() -> None:
    rows = compare("## Goal\n\ntext\n", _measured(), 0.25, KNOWN)
    assert [row.state for row in rows] == ["unreadable"]


def test_services_rows_are_not_measured() -> None:
    rows = compare(_plan(), _measured(), 0.25, KNOWN)
    row = _row(rows, "new external services or daemons")
    assert (row.state, row.measured) == ("not measured", None)
    assert result(rows) == "ok"


def test_impact_row_for_a_module_is_measured_and_others_are_not() -> None:
    rows = compare(_plan() + IMPACT, _measured(net=126), 0.25, KNOWN)
    assert _row(rows, "impact app").state == "over"
    assert _row(rows, "impact Tests").state == "not measured"
    ok = compare(_plan() + IMPACT, _measured(net=125), 0.25, KNOWN)
    assert _row(ok, "impact app").state == "ok"


def test_module_cap_against_measured_lines() -> None:
    over = compare(_plan() + CAPS, _measured(size=201), 0.25, KNOWN)
    at = compare(_plan() + CAPS, _measured(size=200), 0.25, KNOWN)
    assert _row(over, "module cap app").state == "over"
    assert _row(at, "module cap app").state == "ok"
    assert result(over) == "over"
