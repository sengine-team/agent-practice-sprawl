from __future__ import annotations

from pathlib import Path

from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.functions import FunctionMetric, parse_lizard_csv
from agent_practice_sprawl.smells import Smell, load_catalogue
from agent_practice_sprawl.smells_common import function_smells

CATALOGUE = (
    Path(__file__).resolve().parent.parent / "rules" / "smells" / "catalogue.toml"
)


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


def test_bash_functions_fire_no_smell_whose_languages_exclude_bash() -> None:
    funcs = [
        fn("read_approval", path="jellyfin-auto-upgrade.sh", ccn=60, params=6),
        fn("deep", path="jellyfin-auto-upgrade.sh", nesting=9, line=20),
        fn("deep", path="b.py", nesting=9),
    ]
    result = function_smells(funcs, catalogue())
    assert result["smell-too-many-parameters"] == {}
    assert result["smell-deep-nesting"] == {"b.py::deep": 1}
    assert result["smell-file-complexity"] == {}


def test_lizard_bash_rows_fire_no_smell() -> None:
    rows = (
        '20,30,100,6,25,"read_approval@3-27@up.sh","up.sh","read_approval",'
        '"read_approval( a )",3,27,7\n'
        '20,30,100,1,25,"apply@30-55@up.sh","up.sh","apply","apply( )",30,55,1\n'
    )
    funcs = parse_lizard_csv(rows)
    assert [m.path for m in funcs] == ["up.sh", "up.sh"]
    result = function_smells(funcs, catalogue())
    assert result == {
        "smell-too-many-parameters": {},
        "smell-deep-nesting": {},
        "smell-file-complexity": {},
    }
