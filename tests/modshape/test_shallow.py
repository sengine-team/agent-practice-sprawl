from dataclasses import dataclass

from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.modshape.shallow import (
    MODULE_SHALLOW,
    SHALLOW_REASONS,
    Scan,
    Shallow,
    module_shallow,
    shallow_detail,
)


@dataclass(frozen=True)
class E:
    importer: str
    imported: str


@dataclass(frozen=True)
class F:
    path: str
    nloc: int


def _cfg(extra: str = "") -> Config:
    text = '[growth]\nmode = "enforce"\nsource = ["src/**"]\n'
    for n in ("m", "o", "p"):
        text += f'[[module]]\nname = "{n}"\npaths = ["src/{n}/**"]\nbudget_lines = 99\nreason = "t"\n'
        if n == "m":
            text += extra
    text += '[[module]]\nname = "tests.m"\npaths = []\ntests = ["tests/m/**"]\nbudget_lines = 99\nreason = "t"\n'
    return parse_config(text)


def _funcs(count: int, nloc: int, path: str = "src/m/a.py") -> list[F]:
    return [F(path, nloc) for _ in range(count)]


def _run(
    cfg: Config,
    funcs: list[F],
    public: dict[str, int],
    forwarding: dict[str, int],
    edges: list[E],
    tests: set[str],
) -> Shallow:
    return module_shallow(cfg, Scan(funcs, public, forwarding), edges, tests)


def test_depth_alone_does_not_report() -> None:
    found = _run(_cfg(), _funcs(4, 10), {"src/m/a.py": 4}, {}, [], set())
    assert found.counts == {}


def test_forwarding_alone_does_not_report() -> None:
    found = _run(_cfg(), _funcs(4, 50), {"src/m/a.py": 1}, {"src/m/a.py": 2}, [], set())
    assert found.counts == {}


def test_single_caller_alone_does_not_report() -> None:
    edges = [E("src/o/x.py", "src/m/a.py")]
    found = _run(_cfg(), _funcs(1, 40), {"src/m/a.py": 1}, {}, edges, set())
    assert found.counts == {}


def test_depth_and_forwarding_report_with_numbers() -> None:
    found = _run(_cfg(), _funcs(4, 10), {"src/m/a.py": 4}, {"src/m/a.py": 2}, [], set())
    assert found.counts == {"m": 1}
    assert found.reasons["m"] == "depth 10.0 < 15; forwarding 2/4 >= 0.5"


def test_depth_and_single_caller_report() -> None:
    edges = [E("src/o/x.py", "src/m/a.py"), E("src/o/y.py", "src/m/a.py")]
    found = _run(_cfg(), _funcs(2, 10), {"src/m/a.py": 2}, {}, edges, set())
    assert found.reasons["m"] == "depth 10.0 < 15; single caller o, 20 lines < 80"


def test_forwarding_and_single_caller_report() -> None:
    edges = [E("src/o/x.py", "src/m/a.py")]
    found = _run(
        _cfg(), _funcs(2, 30), {"src/m/a.py": 1}, {"src/m/a.py": 1}, edges, set()
    )
    assert found.counts == {"m": 1}


def test_two_callers_are_not_single() -> None:
    edges = [E("src/o/x.py", "src/m/a.py"), E("src/p/x.py", "src/m/a.py")]
    found = _run(
        _cfg(), _funcs(2, 30), {"src/m/a.py": 1}, {"src/m/a.py": 1}, edges, set()
    )
    assert found.counts == {}


def test_no_public_symbols_is_skipped() -> None:
    found = _run(_cfg(), _funcs(4, 1), {}, {"src/m/a.py": 4}, [], set())
    assert found.counts == {}


def test_entry_module_is_skipped() -> None:
    found = _run(
        _cfg("entry = true\n"),
        _funcs(4, 10),
        {"src/m/a.py": 4},
        {"src/m/a.py": 2},
        [],
        set(),
    )
    assert found.counts == {}


def test_test_module_is_skipped() -> None:
    path = "tests/m/t.py"
    found = _run(_cfg(), _funcs(4, 10, path), {path: 4}, {path: 2}, [], {path})
    assert found.counts == {}


def test_detail_names_the_reasons() -> None:
    extra = {SHALLOW_REASONS: {"m": "depth 1.0 < 15; forwarding 1/1 >= 0.5"}}
    text = shallow_detail(MODULE_SHALLOW, "m", 1, "none", extra)
    assert text is not None
    assert "depth 1.0 < 15; forwarding 1/1 >= 0.5" in text
    assert shallow_detail("other", "m", 1, "none", extra) is None
