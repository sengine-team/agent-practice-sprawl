from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.readers.functions import (
    LIZARD_ENV,
    FunctionMetric,
    parse_lizard_csv,
    run_lizard,
)
from agent_practice_sprawl.smells.catalogue import load_catalogue
from agent_practice_sprawl.smells.common import function_smells

if TYPE_CHECKING:
    from agent_practice_sprawl.smells.entries import Smell

CATALOGUE = Path(__file__).resolve().parents[2] / "rules" / "smells" / "catalogue.toml"


def catalogue(config: str = "[growth]\n") -> dict[str, Smell]:
    return load_catalogue(CATALOGUE, parse_config(config))


def fn(
    name: str,
    *,
    path: str = "a.py",
    ccn: int = 1,
    params: int = 0,
    nesting: int | None = 0,
    line: int = 1,
) -> FunctionMetric:
    return FunctionMetric(path, name, ccn, 3, line, line + 2, params, nesting)


def test_six_params_fires_five_does_not() -> None:
    funcs = [fn("six", params=6), fn("five", params=5, line=10)]
    result = function_smells(funcs, catalogue())
    assert result["smell-too-many-parameters"] == {"a.py::six": 1}


def test_file_complexity_sums_ccn() -> None:
    funcs = [
        fn("a", ccn=30),
        fn("b", ccn=20, line=10),
        fn("c", ccn=30, path="b.py"),
        fn("d", ccn=21, path="b.py", line=10),
    ]
    result = function_smells(funcs, catalogue())
    assert result["smell-file-complexity"] == {"b.py::<module>": 1}


def test_nesting_none_when_extension_missing() -> None:
    row = '5,4,27,6,5,"f@1-5@a.py","a.py","f","f( a )",1,5\n'
    (parsed,) = parse_lizard_csv(row)
    assert parsed.nesting is None
    assert parsed.params == 6
    result = function_smells([parsed], catalogue())
    assert result["smell-deep-nesting"] == {}


def test_nesting_column_is_read_and_over_five_fires() -> None:
    rows = (
        '5,4,27,2,5,"deep@1-5@a.py","a.py","deep","deep( a )",1,5,6\n'
        '5,4,27,2,5,"flat@9-12@a.py","a.py","flat","flat( a )",9,12,5\n'
    )
    result = function_smells(parse_lizard_csv(rows), catalogue())
    assert result["smell-deep-nesting"] == {"a.py::deep": 1}


def test_threshold_override_and_off() -> None:
    cat = catalogue(
        "[smells.too-many-parameters]\nthreshold = 2\n"
        "[smells.deep-nesting]\nseverity = 'off'\n"
    )
    result = function_smells([fn("f", params=3, nesting=9)], cat)
    assert result["smell-too-many-parameters"] == {"a.py::f": 1}
    assert "smell-deep-nesting" not in result


def test_overloads_count_separately() -> None:
    funcs = [fn("f", params=6), fn("f", params=7, line=10)]
    result = function_smells(funcs, catalogue())
    assert result["smell-too-many-parameters"] == {"a.py::f": 1, "a.py::f#2": 1}


def test_self_counts_as_a_parameter() -> None:
    row = '3,1,20,6,3,"m@1-3@a.py","a.py","m","m( self , a , b , c , d , e )",1,3,0\n'
    result = function_smells(parse_lizard_csv(row), catalogue())
    assert result["smell-too-many-parameters"] == {"a.py::m": 1}


def test_bash_functions_fire_function_smells() -> None:
    funcs = [
        fn("read_approval", path="service-upgrade.sh", ccn=30, params=6),
        fn("deep", path="service-upgrade.sh", ccn=21, nesting=9, line=40),
        fn("flat", path="lib.bash", ccn=10, nesting=5),
    ]
    result = function_smells(funcs, catalogue())
    assert result["smell-too-many-parameters"] == {
        "service-upgrade.sh::read_approval": 1
    }
    assert result["smell-deep-nesting"] == {"service-upgrade.sh::deep": 1}
    assert result["smell-file-complexity"] == {"service-upgrade.sh::<module>": 1}


def test_suffix_outside_catalogue_languages_fires_no_smell() -> None:
    funcs = [fn("f", path="a.go", ccn=60, params=9, nesting=9)]
    result = function_smells(funcs, catalogue())
    assert result == {
        "smell-too-many-parameters": {},
        "smell-deep-nesting": {},
        "smell-file-complexity": {},
    }


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "lizard"
LOW_LIMITS = (
    "[smells.deep-nesting]\nthreshold = 1\n[smells.file-complexity]\nthreshold = 7\n"
)


def assert_bash_fixture_smells(funcs: list[FunctionMetric]) -> None:
    assert [(m.name, m.ccn, m.params, m.nesting) for m in funcs] == [
        ("read_approval", 5, 0, 2),
        ("apply", 3, 0, 1),
    ]
    result = function_smells(funcs, catalogue(LOW_LIMITS))
    assert result["smell-too-many-parameters"] == {}
    assert result["smell-deep-nesting"] == {"upgrade.sh::read_approval": 1}
    assert result["smell-file-complexity"] == {"upgrade.sh::<module>": 1}


def test_recorded_lizard_rows_of_bash_fixture_fire() -> None:
    rows = (FIXTURE / "upgrade.csv").read_text(encoding="utf-8")
    assert_bash_fixture_smells(parse_lizard_csv(rows))


@pytest.mark.skipif(shutil.which("uvx") is None, reason="uvx is not on PATH")
def test_lizard_measures_bash_fixture(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(LIZARD_ENV, raising=False)
    funcs = run_lizard(FIXTURE, ["upgrade.sh"])
    assert isinstance(funcs, list)
    assert_bash_fixture_smells(funcs)


SIX = "self, a, b, c, d, e"


@pytest.mark.parametrize(
    ("source", "line", "params", "counted"),
    [
        (f"class A(Base):\n    @override\n    def f({SIX}): ...\n", 3, 6, False),
        (f"class A(Base):\n    def f({SIX}): ...\n", 2, 6, True),
        (
            f"class B:\n def f({SIX}): ...\nclass A(B):\n def f({SIX}): ...\n",
            4,
            6,
            False,
        ),
        (
            f"class B:\n def f({SIX}): ...\nclass A(B):\n def f({SIX}): ...\n",
            2,
            6,
            True,
        ),
        (f"class B:\n def f(self): ...\nclass A(B):\n def f({SIX}): ...\n", 4, 6, True),
        (f"class A:\n    @override\n    def f({SIX}): ...\n", 3, 6, True),
        (f"class A(object):\n    @override\n    def f({SIX}): ...\n", 3, 6, True),
        (
            f"class B: ...\nclass A(B):\n    @override\n    def f({SIX}): ...\n",
            4,
            6,
            True,
        ),
        (
            f"class B(Lib): ...\nclass A(B):\n    @override\n    def f({SIX}): ...\n",
            4,
            6,
            False,
        ),
        (f"class A(Base):\n    @override\n    def __init__({SIX}): ...\n", 3, 6, True),
        ("def broken(:\n", 1, 6, True),
    ],
)
def test_parameters_a_base_class_fixes_do_not_count(
    tmp_path: Path, source: str, line: int, params: int, counted: bool
) -> None:
    (tmp_path / "a.py").write_text(source, encoding="utf-8")
    result = function_smells([fn("f", params=params, line=line)], catalogue(), tmp_path)
    assert result["smell-too-many-parameters"] == ({"a.py::f": 1} if counted else {})
