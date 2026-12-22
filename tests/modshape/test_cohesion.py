from dataclasses import dataclass

import pytest
from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.modshape.cohesion import (
    GROUPS_KEY,
    SECTION,
    cohesion_detail,
    cohesion_value,
    module_cohesion,
)


@dataclass(frozen=True)
class E:
    importer: str
    imported: str


def _cfg() -> Config:
    text = '[growth]\nmode = "enforce"\nsource = ["src/**"]\n'
    for n in "mo":
        text += f'[[module]]\nname = "{n}"\npaths = ["src/{n}/**"]\nbudget_lines = 99\nreason = "t"\n'
    return parse_config(text)


def _m(*names: str) -> list[str]:
    return [f"src/m/{n}.py" for n in names]


def _e(a: str, b: str) -> E:
    return E(f"src/m/{a}.py", f"src/m/{b}.py")


def test_linked_module_is_one_group() -> None:
    found = module_cohesion(
        _cfg(), _m("a", "b", "c"), [_e("a", "b"), _e("b", "c")], set()
    )
    assert found.counts == {}


def test_two_unlinked_groups_are_reported() -> None:
    found = module_cohesion(
        _cfg(), _m("a", "b", "c", "d"), [_e("a", "b"), _e("c", "d")], set()
    )
    assert found.counts == {"m": 2}
    assert found.groups["m"] == [_m("a", "b"), _m("c", "d")]


def test_shared_outside_consumer_joins_groups() -> None:
    edges = [
        _e("a", "b"),
        _e("c", "d"),
        E("src/o/x.py", "src/m/a.py"),
        E("src/o/y.py", "src/m/c.py"),
    ]
    found = module_cohesion(_cfg(), _m("a", "b", "c", "d"), edges, set())
    assert found.counts == {}


def test_single_file_and_surface_only_skipped() -> None:
    assert module_cohesion(_cfg(), _m("a"), [], set()).counts == {}
    headers = ["src/m/a.h", "src/m/b.hpp", "src/m/__init__.py"]
    assert module_cohesion(_cfg(), headers, [], set()).counts == {}
    assert (
        module_cohesion(
            _cfg(), ["src/m/__init__.py", *_m("a", "b")], [_e("a", "b")], set()
        ).counts
        == {}
    )


def test_two_files_with_shared_consumer_not_reported() -> None:
    edges = [E("src/o/x.py", "src/m/a.py"), E("src/o/x.py", "src/m/b.py")]
    assert module_cohesion(_cfg(), _m("a", "b"), edges, set()).counts == {}


def test_three_thin_files_fall_below_floor() -> None:
    edges = [_e("a", "b"), E("src/o/x.py", "src/m/a.py"), E("src/o/x.py", "src/m/c.py")]
    assert module_cohesion(
        _cfg(),
        _m("a", "b", "c", "d", "e"),
        edges + [E("src/o/x.py", f"src/m/{n}.py") for n in "de"],
        set(),
    ).counts == {"m": 1}


def test_two_files_unlinked_fall_below_floor() -> None:
    assert module_cohesion(_cfg(), _m("a", "b"), [], set()).counts == {"m": 2}


def test_test_files_left_out() -> None:
    files = [*_m("a", "b"), "src/m/test_x.py"]
    found = module_cohesion(_cfg(), files, [_e("a", "b")], {"src/m/test_x.py"})
    assert found.counts == {}


@pytest.mark.parametrize(
    ("files", "internal", "value"),
    [(4, 3, 1.0), (5, 4, 1.0), (4, 6, 1.0), (4, 1, 1 / 3), (1, 0, 1.0)],
    ids=["chain", "star", "tangle", "thin", "single"],
)
def test_cohesion_value(files: int, internal: int, value: float) -> None:
    assert cohesion_value(files, internal) == pytest.approx(value)


def test_detail_lists_groups() -> None:
    extra = {GROUPS_KEY: {"m": [["a.py"], ["b.py", "c.py"]]}}
    assert cohesion_detail(SECTION, "m", 2, "none", extra) == (
        "2 file groups (baseline none); split the charter along: a.py; b.py, c.py"
    )
    assert cohesion_detail("other", "m", 2, "none", extra) is None


def _cpp(*names: str) -> list[str]:
    return [f"src/m/{n}" for n in names]


def _inc(a: str, b: str) -> E:
    return E(f"src/m/{a}", f"src/m/{b}")


def test_cpp_files_join_through_their_headers() -> None:
    files = _cpp("app.cpp", "flow.cpp", "mpris.cpp", "app.h", "flow.h")
    edges = [
        _inc("app.cpp", "app.h"),
        _inc("app.h", "flow.h"),  # app.cpp reaches flow.h through its own header.
        _inc("flow.cpp", "flow.h"),
        _inc("mpris.cpp", "flow.h"),
    ]
    assert module_cohesion(_cfg(), files, edges, set()).counts == {}


def test_cpp_files_with_separate_headers_stay_apart() -> None:
    files = _cpp("a.cpp", "b.cpp", "c.cpp", "d.cpp", "a.h", "c.h")
    edges = [
        _inc("a.cpp", "a.h"),
        _inc("b.cpp", "a.h"),
        _inc("c.cpp", "c.h"),
        _inc("d.cpp", "c.h"),
    ]
    found = module_cohesion(_cfg(), files, edges, set())
    assert found.counts == {"m": 2}
    assert found.groups["m"] == [_cpp("a.cpp", "b.cpp"), _cpp("c.cpp", "d.cpp")]


def test_header_cycle_and_test_includer_are_ignored() -> None:
    files = _cpp("a.cpp", "b.cpp", "t.cpp", "a.h", "b.h")
    edges = [
        _inc("a.cpp", "a.h"),
        _inc("a.h", "b.h"),
        _inc("b.h", "a.h"),
        _inc("b.cpp", "b.h"),
        _inc("t.cpp", "a.h"),
    ]
    found = module_cohesion(_cfg(), files, edges, {"src/m/t.cpp"})
    assert found.counts == {}
