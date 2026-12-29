from dataclasses import dataclass

from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.modshape.fan import FAN_IN, FAN_OUT, fan_detail, module_fan
from test_compare import make_b, make_m


@dataclass(frozen=True)
class E:
    importer: str
    imported: str


def _cfg(extra: str = "", names: str = "abcdefg") -> Config:
    text = '[growth]\nmode = "enforce"\nsource = ["src/**"]\n[modshape]\nmax_fan_in = 2\nmax_fan_out = 2\n'
    for n in names:
        text += f'[[module]]\nname = "{n}"\npaths = ["src/{n}/**"]\nbudget_lines = 99\nreason = "t"\n'
        if n == "a":
            text += extra
    return parse_config(text)


def _e(src: str, dst: str, n: int = 0) -> E:
    return E(f"src/{src}/f{n}.py", f"src/{dst}/x.py")


def test_counts_modules_not_files() -> None:
    edges = [_e("a", t, n) for t in "bcd" for n in range(3)]
    assert module_fan(_cfg(), edges, set()).fan_out == {"a": 3}


def test_tests_left_out() -> None:
    edges = [
        _e("a", "b"),
        _e("a", "c"),
        E("tests/t.py", "src/d/x.py"),
        E("src/a/f.py", "tests/h.py"),
    ]
    assert module_fan(_cfg(), edges, {"tests/t.py", "tests/h.py"}).fan_out == {}


def test_stable_base_skipped_for_fan_in() -> None:
    edges = [_e(s, "a") for s in "bcd"]
    assert module_fan(_cfg(), edges, set()).fan_in == {}
    edges.append(_e("a", "e"))
    assert module_fan(_cfg(), edges, set()).fan_in == {"a": 3}


def test_module_limits_override_default() -> None:
    edges = [_e("a", t) for t in "bcd"] + [_e(s, "a") for s in "efg"]
    found = module_fan(_cfg("max_fan_in = 5\nmax_fan_out = 3\n"), edges, set())
    assert (found.fan_in, found.fan_out) == ({}, {})


def test_entry_module_has_no_fan_out_limit() -> None:
    edges = [_e("a", t) for t in "bcd"]
    assert module_fan(_cfg("entry = true\n"), edges, set()).fan_out == {}


def test_unassigned_is_an_end_never_reported() -> None:
    edges = [E("other/x.py", f"src/{t}/x.py") for t in "abc"] + [_e("a", "unassigned")]
    edges += [E(f"src/{s}/x.py", "other/y.py") for s in "bcd"]
    found = module_fan(_cfg(), edges, set())
    assert "unassigned" not in found.fan_in | found.fan_out


def test_static_hub_note() -> None:
    edges = [_e("a", "b"), _e("a", "c"), _e("d", "a"), _e("e", "a")]
    assert module_fan(_cfg(), edges, set()).notes == (
        "static hub a: fan-in 2 of 2, fan-out 2 of 2",
    )


def test_maxima_cover_modules_below_their_limit_and_stable_bases() -> None:
    edges = [_e("a", "b"), _e("c", "b"), _e("d", "b"), _e("a", "c")]
    found = module_fan(_cfg("entry = true\n"), edges, set())
    assert (found.max_in, found.max_out) == (3, 2)
    assert found.extra() == {"max_module_fan_in": 3, "max_module_fan_out": 2}
    empty = module_fan(_cfg(), [], set())
    assert (empty.max_in, empty.max_out) == (0, 0)


def test_detail_and_ratchet() -> None:
    cfg = _cfg()
    assert fan_detail(FAN_OUT, "a", 3, "none", cfg) is not None
    assert "limit 2" in (fan_detail(FAN_IN, "a", 3, "3", cfg) or "")
    assert fan_detail("other", "a", 3, "3", cfg) is None
    m = make_m({FAN_OUT: {"a": 3}})
    assert [
        f.kind
        for f in compare(m, make_b({FAN_OUT: {"a": 3}}), cfg)
        if f.kind == FAN_OUT
    ] == []
    grew = [
        f
        for f in compare(make_m({FAN_OUT: {"a": 4}}), make_b({FAN_OUT: {"a": 3}}), cfg)
        if f.kind == FAN_OUT
    ]
    assert len(grew) == 1
    assert "imports 4 modules" in grew[0].detail
