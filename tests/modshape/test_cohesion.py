from collections.abc import Callable
from dataclasses import dataclass

import pytest
from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.modshape.cohesion import (
    COHESION_GROUPS,
    MODULE_COHESION,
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


def test_two_files_with_different_consumers_are_reported() -> None:
    edges = [E("src/o/x.py", "src/m/a.py"), E("src/p/y.py", "src/m/b.py")]
    assert module_cohesion(_cfg(), _m("a", "b"), edges, set()).counts == {"m": 2}


def _read(texts: dict[str, str]) -> Callable[[str], str]:
    return lambda path: texts.get(path, "")


_MAIN = 'if __name__ == "__main__":\n    main()\n'


def test_files_nothing_imports_are_not_groups() -> None:
    """A script, a tool's config file or a worker started by name stands alone."""
    files = [*_m("a", "b", "script"), "src/m/vite.config.ts", "src/m/env.d.ts"]
    edges = [
        _e("a", "b"),
        E("src/m/script.py", "src/o/x.py"),
        E("tests/test_script.py", "src/m/script.py"),
    ]
    tests = {"tests/test_script.py"}
    read = _read({"src/m/script.py": "#!/usr/bin/env python3\n"})
    assert module_cohesion(_cfg(), files, edges, tests, read).counts == {}
    workers = _read(dict.fromkeys(_m("train", "evaluate"), _MAIN))
    found = module_cohesion(_cfg(), _m("train", "evaluate"), [], set(), workers)
    assert found.counts == {}


@pytest.mark.parametrize(
    "name",
    [
        "__main__.py",
        "conftest.py",
        "setup.py",
        "manage.py",
        "vite.config.mts",
        "e.d.ts",
    ],
)
def test_a_known_file_name_is_started_by_name(name: str) -> None:
    files = [*_m("a", "b"), f"src/m/{name}"]
    assert module_cohesion(_cfg(), files, [_e("a", "b")], set()).counts == {}


@pytest.mark.parametrize(
    "path",
    ["test/setup.ts", "tests/setup.js", "__tests__/setup.mts", "setupTests.tsx"],
)
def test_a_test_setup_file_is_started_by_name(path: str) -> None:
    files = [*_m("a", "b"), f"src/m/{path}"]
    assert module_cohesion(_cfg(), files, [_e("a", "b")], set()).counts == {}


def test_a_setup_module_outside_a_test_folder_is_counted() -> None:
    files = [*_m("a", "b"), "src/m/setup.ts"]
    found = module_cohesion(_cfg(), files, [_e("a", "b")], set())
    assert found.counts == {"m": 2}


def test_a_declared_script_entry_point_is_started_by_name() -> None:
    files = _m("a", "b", "serve", "dead")
    pyproject = '[project.scripts]\nserve = "m.serve:main"\n'
    read = _read({"pyproject.toml": pyproject})
    found = module_cohesion(_cfg(), files, [_e("a", "b")], set(), read)
    assert found.groups["m"] == [_m("a", "b"), _m("dead")]


@pytest.mark.parametrize(
    "pyproject",
    ["[project\n", "project = 1\n", '[project.scripts]\nx = "serve:main"\n'],
    ids=["broken", "not-a-table", "shorter-name"],
)
def test_an_unmatched_script_entry_leaves_the_file_counted(pyproject: str) -> None:
    read = _read({"pyproject.toml": pyproject})
    files = _m("a", "b", "serve")
    found = module_cohesion(_cfg(), files, [_e("a", "b")], set(), read)
    assert found.counts == {"m": 2}


def test_an_init_with_a_small_definition_joins_only_what_it_uses() -> None:
    init = (
        "from m.a import A\nfrom .b import run\nfrom . import c\n"
        '__all__ = ["A", "run", "c", "version"]\n'
        "def version() -> str:\n    return c.VERSION\n"
    )
    edges = [_e("__init__", n) for n in "abc"] + [_e("d", "__init__")]
    read = _read({"src/m/__init__.py": init})
    files = _m("__init__", "a", "b", "c", "d")
    found = module_cohesion(_cfg(), files, edges, set(), read)
    assert found.groups["m"] == [_m("a"), _m("b"), _m("c", "d")]


@pytest.mark.parametrize(
    "code",
    [
        "def f(x: 'A') -> 'B': ...\n",
        "def f(*a: 'list[A]', **k: list['B']) -> None: ...\n",
        "class K:\n    a: 'A | None'\n    b: Annotated['B', 'meta']\n",
    ],
    ids=["plain", "nested", "class-field"],
)
def test_a_quoted_annotation_in_an_init_is_a_use(code: str) -> None:
    init = f"from m.a import A\nfrom m.b import B\n{code}"
    edges = [_e("__init__", "a"), _e("__init__", "b"), _e("c", "__init__")]
    read = _read({"src/m/__init__.py": init})
    files = _m("__init__", "a", "b", "c")
    assert module_cohesion(_cfg(), files, edges, set(), read).counts == {}


@pytest.mark.parametrize(
    "annotation",
    ["Literal['B']", "Annotated[int, 'B']", "'not an expression('"],
)
def test_a_string_that_is_no_annotation_is_not_a_use(annotation: str) -> None:
    init = f"from m.a import A\nfrom m.b import B\ndef f(x: {annotation}) -> A: ...\n"
    edges = [_e("__init__", "a"), _e("__init__", "b"), _e("c", "__init__")]
    read = _read({"src/m/__init__.py": init})
    files = _m("__init__", "a", "b", "c")
    found = module_cohesion(_cfg(), files, edges, set(), read)
    assert found.groups["m"] == [_m("a", "c"), _m("b")]


def test_unrelated_unimported_files_are_reported() -> None:
    files = _m(*(f"cmd{n}" for n in range(5)))
    edges = [E(path, "src/o/x.py") for path in files]
    assert module_cohesion(_cfg(), files, edges, set()).counts == {"m": 5}


def test_a_dead_file_that_imports_only_outside_is_reported() -> None:
    edges = [_e("a", "b"), E("src/m/dead.py", "src/o/x.py")]
    found = module_cohesion(_cfg(), _m("a", "b", "dead"), edges, set())
    assert found.counts == {"m": 2}


def test_cpp_files_with_another_modules_headers_are_kept() -> None:
    files = _cpp("a.cpp", "b.cpp", "c.cpp")
    edges = [E(path, path.replace("src/m", "src/o")[:-3] + "h") for path in files]
    assert module_cohesion(_cfg(), files, edges, set()).counts == {"m": 3}


def test_a_file_nothing_imports_still_links_what_it_imports() -> None:
    edges = [
        _e("main", "a"),
        _e("main", "b"),
        E("src/o/x.py", "src/m/a.py"),
        E("src/p/y.py", "src/m/b.py"),
    ]
    assert module_cohesion(_cfg(), _m("main", "a", "b"), edges, set()).counts == {}


def test_package_code_in_init_joins_the_files_it_links() -> None:
    edges = [
        _e("command", "__init__"),
        _e("__init__", "measure"),
        _e("__init__", "rows"),
        E("src/o/x.py", "src/m/command.py"),
    ]
    files = _m("__init__", "command", "measure", "rows")
    code = (
        "from m import measure\nfrom .rows import Row\nfrom .a import deep\n"
        "def run() -> Row:\n    return measure.go(deep)\n"
    )
    read = _read({"src/m/__init__.py": code})
    assert module_cohesion(_cfg(), files, edges, set(), read).counts == {}
    nested = _e("__init__", "a/__init__")  # Sorts before every other linked file.
    assert module_cohesion(_cfg(), files, [*edges, nested], set(), read).counts == {}


@pytest.mark.parametrize(
    "init",
    [
        "from m.a import A\n",
        '__version__ = "1.0"\n__all__ = ["A"]\n',
        "def __getattr__(name: str) -> object: ...\n",
        "def broken(:\n",
    ],
    ids=["reexport", "constant", "lazy", "syntax-error"],
)
@pytest.mark.parametrize("user", ["d", "cli"])
def test_an_init_without_code_of_its_own_joins_nothing(init: str, user: str) -> None:
    names = ("a", "b", "c", "d")
    edges = [_e("__init__", n) for n in names] + [_e(user, "__init__")]
    files = _m("__init__", *names, user)
    read = _read({"src/m/__init__.py": init})
    counts = module_cohesion(_cfg(), set(files), edges, set(), read).counts
    assert counts == {"m": len(set(files)) - 1}


@pytest.mark.parametrize(
    "init",
    [
        "from m import a, b\nclass A(a.Base, b.Base): ...\n",
        "import m.a\nfrom m.b import x\n"
        "try:\n    async def f() -> None:\n        m.a.go(x)\nexcept E: ...\n",
    ],
    ids=["class", "nested"],
)
def test_an_init_with_code_of_its_own_joins(init: str) -> None:
    edges = [_e("__init__", "a"), _e("__init__", "b"), _e("b", "__init__")]
    read = _read({"src/m/__init__.py": init})
    files = _m("__init__", "a", "b")
    assert module_cohesion(_cfg(), files, edges, set(), read).counts == {}


_PASSED_ON = "from m.a import A\nfrom .b import B as Bee\nfrom .deep import C\n"
_FACADE = {
    "src/m/__init__.py": _PASSED_ON,
    "src/m/deep/__init__.py": "from m.deep.c import C\n",
}
_FACADE_EDGES = [
    _e("__init__", "a"),
    _e("__init__", "b"),
    _e("__init__", "deep/__init__"),
    _e("deep/__init__", "deep/c"),
]


@pytest.mark.parametrize(
    ("user", "names", "groups"),
    [
        ("src/m/d.py", "from m import A, Bee, C", 0),
        ("src/m/d.py", "from . import A, Bee, C", 0),
        ("src/o/x.py", "from m import A, Bee, C", 1),
        ("src/m/d.py", "from m import A", 3),
        ("src/o/x.py", "from m import A, Bee", 2),
        ("src/o/x.py", "from other import A, Bee, C", 3),
        ("src/o/x.py", "from ...... import A, Bee, C", 3),
        ("src/o/x.py", "from m import missing", 3),
        ("src/o/x.py", "import m", 3),
    ],
)
def test_a_name_passed_on_by_an_init_links_its_own_file(
    user: str, names: str, groups: int
) -> None:
    files = {*_m("__init__", "deep/__init__", "a", "b", "deep/c"), user}
    edges = [*_FACADE_EDGES, E(user, "src/m/__init__.py")]
    read = _read({**_FACADE, user: f"{names}\n"})
    counts = module_cohesion(_cfg(), files, edges, set(), read).counts
    assert counts == ({"m": groups} if groups else {})


def test_inits_that_import_each_other_end() -> None:
    edges = [
        _e("__init__", "deep/__init__"),
        _e("deep/__init__", "__init__"),
        _e("__init__", "a"),
        _e("b", "__init__"),
    ]
    texts = {
        "src/m/__init__.py": "from .deep import X\nfrom .a import A\n",
        "src/m/deep/__init__.py": "from m import X\n",
        "src/m/b.py": "from m import X\n",
    }
    found = module_cohesion(_cfg(), _m("a", "b"), edges, set(), _read(texts))
    assert found.counts == {"m": 2}


@pytest.mark.parametrize(
    ("text", "groups"),
    [
        ("import b\n", 0),
        ("from b import go\n", 0),
        ("import json\nimport requests\n", 2),
        ("from .c import b\n", 2),
        ("# import b\n", 2),
    ],
)
def test_a_sibling_imported_by_its_bare_name_is_a_link(text: str, groups: int) -> None:
    read = _read({"src/m/a.py": text})
    found = module_cohesion(_cfg(), _m("a", "b"), [], set(), read)
    assert found.counts == ({"m": groups} if groups else {})


def test_a_standard_library_name_is_not_a_sibling() -> None:
    read = _read({"src/m/a.py": "import json\n"})
    found = module_cohesion(_cfg(), _m("a", "json"), [], set(), read)
    assert found.counts == {"m": 2}


def test_an_init_that_only_exports_joins_nothing() -> None:
    edges = [
        _e("__init__", "a"),
        _e("__init__", "b"),
        E("src/o/x.py", "src/m/__init__.py"),
    ]
    files = _m("__init__", "a", "b")
    assert module_cohesion(_cfg(), files, edges, set()).counts == {"m": 2}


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
    extra = {COHESION_GROUPS: {"m": [["a.py"], ["b.py", "c.py"]]}}
    assert cohesion_detail(MODULE_COHESION, "m", 2, "none", extra) == (
        "2 file groups (baseline none); split the charter along: a.py; b.py, c.py"
    )
    assert cohesion_detail("other", "m", 2, "none", extra) is None


def test_detail_of_one_group_names_no_split() -> None:
    extra = {COHESION_GROUPS: {"m": [["a.py", "b.py", "c.py"]]}}
    assert cohesion_detail(MODULE_COHESION, "m", 1, "none", extra) == (
        "1 file group (baseline none), but its files rarely import each other; "
        "check that they share one job: a.py, b.py, c.py"
    )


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
