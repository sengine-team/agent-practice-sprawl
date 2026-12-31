"""One-implementation abstractions, pass-throughs and middle men (plan 3b, Task 2)."""

from __future__ import annotations

import os
import shutil
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.checks import design_sources
from agent_practice_sprawl.checks.details import section_severity
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.checks.registry import REGISTRY
from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.inspect.abstractions import single_impl
from agent_practice_sprawl.inspect.architecture import (
    MIDDLE_MAN,
    PASSTHROUGH,
    SINGLE_IMPL,
)
from agent_practice_sprawl.inspect.forwards import (
    argument_names,
    is_forward,
    parameter_names,
)
from agent_practice_sprawl.inspect.leftovers import arch_detail
from agent_practice_sprawl.inspect.passthrough_files import middle_men, passthroughs
from agent_practice_sprawl.inspect.structure import structure_counts
from agent_practice_sprawl.readers.astgrep import ASTGREP_ENV, SGCONFIG, run_astgrep
from agent_practice_sprawl.readers.functions import FunctionMetric
from agent_practice_sprawl.readers.matches import Match
from agent_practice_sprawl.readers.tool_result import ToolResult

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

ast_grep_needed = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


CFG = parse_config("")


def cfg_with(seams: str = "") -> Config:
    return parse_config(
        f'[growth]\ntests = ["tests/**"]\n[architecture]\nseams = [{seams}]\n'
    )


def abstract(lang: str, path: str, name: str) -> Match:
    return Match(f"arch-abstract-{lang}", path, 1, {"NAME": name})


def py_class(path: str, name: str, bases: str) -> Match:
    return Match("arch-implements-python", path, 5, {"NAME": name, "BASES": bases})


def fn(path: str, line: int) -> FunctionMetric:
    return FunctionMetric(path, f"f{line}", 1, 2, line, line + 1)


def forwarder(
    path: str, line: int, params: str, args: str, callee: str = "x.y"
) -> Match:
    captures = {"PARAMS": params, "ARGS": args, "CALLEE": callee}
    return Match("arch-passthrough-python", path, line, captures)


def method(path: str, line: int, cls: str) -> Match:
    return Match("arch-method-python", path, line, {"CLS": cls})


# --- the six named tests ---------------------------------------------------------


def test_protocol_with_one_impl_warns() -> None:
    matches = [
        abstract("python", "pkg/store.py", "Store"),
        py_class("pkg/disk.py", "DiskStore", "(Store)"),
    ]
    assert single_impl(matches, cfg_with()) == ["pkg/store.py::Store"]
    two = [*matches, py_class("pkg/mem.py", "MemStore", "(Store)")]
    assert single_impl(two, cfg_with()) == []
    assert section_severity(SINGLE_IMPL, CFG) == "warn"
    assert section_severity(PASSTHROUGH, CFG) == "warn"
    assert section_severity(MIDDLE_MAN, CFG) == "warn"


def test_test_double_not_counted() -> None:
    real = [
        abstract("python", "pkg/store.py", "Store"),
        py_class("pkg/disk.py", "DiskStore", "(Store)"),
    ]
    double = py_class("tests/fakes.py", "FakeStore", "(Store)")
    assert single_impl([*real, double], cfg_with()) == ["pkg/store.py::Store"]
    only_double = [real[0], double]
    assert single_impl(only_double, cfg_with()) == []
    declared_in_tests = [abstract("python", "tests/base.py", "Base"), real[1]]
    assert single_impl(declared_in_tests, cfg_with()) == []


def test_seam_exempt() -> None:
    matches = [
        abstract("python", "pkg/store.py", "Store"),
        py_class("pkg/disk.py", "DiskStore", "(Store)"),
    ]
    seam = cfg_with(seams='"pkg/store.py::Store"')
    assert single_impl(matches, seam) == []
    other = cfg_with(seams='"pkg/other.py::Store"')
    assert single_impl(matches, other) == ["pkg/store.py::Store"]


def test_forwarding_function_found() -> None:
    funcs = [fn("pkg/a.py", 1), fn("pkg/a.py", 5), fn("pkg/b.py", 1)]
    matches = [
        forwarder("pkg/a.py", 1, "(self, a: int, *r, **k)", "(a, *r, **k)"),
        forwarder("pkg/a.py", 5, "(x, y=2)", "(x=x, y=y)", callee="g"),
        forwarder("pkg/b.py", 1, "(a)", "(a)", callee="g"),
    ]
    assert passthroughs(matches, funcs) == {"pkg/a.py": 2, "pkg/b.py": 1}
    outside = [forwarder("pkg/c.py", 1, "(a)", "(a)")]
    assert passthroughs(outside, funcs) == {}


def test_reordered_args_not_passthrough() -> None:
    funcs = [fn("pkg/a.py", n) for n in (1, 5, 9, 13, 17)]
    matches = [
        forwarder("pkg/a.py", 1, "(a, b)", "(b, a)"),
        forwarder("pkg/a.py", 5, "(a, b)", "(a)"),
        forwarder("pkg/a.py", 9, "(a)", "(a, 1)"),
        forwarder("pkg/a.py", 13, "(a)", "(a=b)"),
        forwarder("pkg/a.py", 17, "(a)", "(a + 1)"),
    ]
    assert passthroughs(matches, funcs) == {}


def test_half_delegating_class_is_middle_man() -> None:
    funcs = [fn("pkg/w.py", n) for n in (1, 4, 7, 10)]
    methods = [method("pkg/w.py", n, "Wrapper") for n in (1, 4, 7, 10)]
    half = [
        forwarder("pkg/w.py", 1, "(self, a)", "(a)"),
        forwarder("pkg/w.py", 4, "(self)", "()"),
    ]
    assert middle_men([*methods, *half], funcs) == ["pkg/w.py::Wrapper"]
    fewer = half[:1]
    assert middle_men([*methods, *fewer], funcs) == []


# --- details of the rules --------------------------------------------------------


def test_self_and_keywords_in_the_comparison() -> None:
    assert parameter_names("(self, a: int = 3, *r, **k)") == ["a", "*r", "**k"]
    assert argument_names("(a, *r, **k)") == ["a", "*r", "**k"]
    assert argument_names("(self, a)") == ["a"]
    assert argument_names("(a=a, b=c, d == e)") == ["a", "b=c", "d == e"]
    assert parameter_names("(&mut self, mut x: i32, y: &str)") == ["x", "y"]
    assert parameter_names("(k: string, y?: number, ...r: number[])") == [
        "k",
        "y",
        "...r",
    ]
    assert parameter_names("(a: Dict[str, int], b)") == ["a", "b"]


@pytest.mark.parametrize(
    ("params", "args", "callee"),
    [
        ("(request, *, timeout)", "(request, timeout=timeout)", "opener(Https).open"),
        ("()", "()", "dt.datetime.now(tz=dt.UTC).date().isoformat"),
        ("()", "()", 'Path("/dev/nvidia0").exists'),
        ("()", "()", '(PROC_ROOT / "self").exists'),
        ("(self, key)", "(key)", "self.many((key,)).get"),
        ("(a)", "(a)", 'cast("Client", connect(URL)).send'),
    ],
)
def test_a_function_that_builds_its_callee_is_no_forward(
    params: str, args: str, callee: str
) -> None:
    assert not is_forward(forwarder("a.py", 1, params, args, callee=callee))


@pytest.mark.parametrize(
    ("params", "args", "callee"),
    [
        ("(self, a)", "(a)", "self.client().send"),
        ("(a)", "(a)", "make()"),
        ("()", "()", "time.time_ns"),
        ("(a)", "(a)", "other.name"),
        ("(a)", "(a)", "(await client).send"),
        ("(int a)", "(a)", "reinterpret_cast<Impl*>(impl_)->send"),
        ("(int a)", "(a)", "static_cast<Base<int>*>(this)->run"),
        ("(self, a)", "(a)", 'typing.cast("Client", self.c).send'),
        ("(self, a)", "(a)", "cast(dict[str, int], self.c).get"),
    ],
)
def test_a_plain_receiver_is_still_a_forward(
    params: str, args: str, callee: str
) -> None:
    assert is_forward(forwarder("a.py", 1, params, args, callee=callee))


def test_cpp_parameter_text_and_forwarding_arguments() -> None:
    assert parameter_names("(int const& x, T&& y, int z = 1)") == ["x", "y", "z"]
    assert parameter_names("(const std::string& name)") == ["name"]
    assert parameter_names("(MyType name, char buf[MAX], const int&)") == [
        "name",
        "buf",
        "const int&",
    ]
    assert parameter_names("(ref mut x: i32, { a, b })") == ["ref mut x", "{ a, b }"]
    assert argument_names("(this->x, std::forward<T>(y), std::move(z))") == [
        "x",
        "y",
        "z",
    ]
    assert argument_names("(std::forward<const T&>(y))") == ["y"]
    assert argument_names("(move(x), forward<T>(y))") == ["move(x)", "forward<T>(y)"]
    assert argument_names("(::std::move(z), std::forward<std::vector<T>>(w))") == [
        "z",
        "w",
    ]
    funcs = [fn("a.cpp", 1)]
    call = forwarder("a.cpp", 1, "()", "()", callee="this->run")
    assert passthroughs([call], funcs) == {"a.cpp": 1}


def test_function_without_parameters_needs_a_method_call() -> None:
    funcs = [fn("a.py", 1), fn("a.py", 5)]
    bare = forwarder("a.py", 1, "()", "()", callee="run")
    method_call = forwarder("a.py", 5, "(self)", "()", callee="self._x.x")
    assert passthroughs([bare, method_call], funcs) == {"a.py": 1}


def test_one_method_class_is_not_a_middle_man() -> None:
    """Ruling 3b-I: a middle man needs at least two methods; one is a pass-through."""
    funcs = [fn("a.py", 1)]
    matches = [method("a.py", 1, "Solo"), forwarder("a.py", 1, "(self, a)", "(a)")]
    assert middle_men(matches, funcs) == []
    assert passthroughs(matches, funcs) == {"a.py": 1}


def test_sub_abstraction_and_same_name_abstractions_are_skipped() -> None:
    base = [
        abstract("python", "a.py", "Base"),
        abstract("python", "a.py", "Mid"),
        py_class("a.py", "Mid", "(Base, Protocol)"),
        py_class("b.py", "Impl", "(Mid)"),
    ]
    # Mid extends Base but is an abstraction itself, so Base has no implementer.
    assert single_impl(base, cfg_with()) == ["a.py::Mid"]
    twice = [
        abstract("python", "a.py", "Store"),
        abstract("python", "b.py", "Store"),
        py_class("c.py", "Impl", "(Store)"),
    ]
    assert single_impl(twice, cfg_with()) == []


def test_implements_in_other_languages() -> None:
    ts = [
        abstract("ts", "web/store.ts", "Store"),
        Match(
            "arch-implements-tsx",
            "web/disk.tsx",
            3,
            {"NAME": "Disk", "HERITAGE": "extends X implements Store, Other<T>"},
        ),
    ]
    assert single_impl(ts, cfg_with()) == ["web/store.ts::Store"]
    rust = [
        abstract("rust", "src/store.rs", "Store"),
        Match("arch-implements-rust", "src/a.rs", 1, {"NAME": "A", "TRAIT": "Store"}),
        Match("arch-implements-rust", "src/b.rs", 1, {"NAME": "B", "TRAIT": "Other"}),
    ]
    assert single_impl(rust, cfg_with()) == ["src/store.rs::Store"]
    cpp = [
        abstract("cpp", "inc/shape.hpp", "Shape"),
        Match(
            "arch-implements-cpp",
            "inc/circle.hpp",
            1,
            {"NAME": "Circle", "BASES": ": public Shape, private Mixin<int>"},
        ),
    ]
    assert single_impl(cpp, cfg_with()) == ["inc/shape.hpp::Shape"]
    mixed = [abstract("ts", "a.ts", "Store"), py_class("a.py", "Impl", "(Store)")]
    assert single_impl(mixed, cfg_with()) == []


def test_structure_counts_shapes_the_sections() -> None:
    funcs = [fn("pkg/a.py", 1), fn("tests/t.py", 1)]
    matches = [
        abstract("python", "pkg/store.py", "Store"),
        py_class("pkg/disk.py", "DiskStore", "(Store)"),
        forwarder("pkg/a.py", 1, "(a)", "(a)"),
        forwarder("tests/t.py", 1, "(a)", "(a)"),
    ]
    counts = structure_counts(matches, funcs, cfg_with(), {"pkg/a.py"})
    assert counts == {
        SINGLE_IMPL: {"pkg/store.py::Store": 1},
        PASSTHROUGH: {"pkg/a.py::<module>": 1},
        MIDDLE_MAN: {},
    }


def test_details_are_worded_for_each_section() -> None:
    for section in (SINGLE_IMPL, PASSTHROUGH, MIDDLE_MAN):
        assert arch_detail(section, "a.py::X", 2, "1", {}) is not None


def test_structure_source_needs_the_scan_and_lizard(tmp_path: Path) -> None:
    source = next(s for s in REGISTRY if s.name == "structure")
    assert source.requires == ("astgrep", "lizard")
    shared = SharedInputs(files=["pkg/a.py"], test_files=[])
    result = design_sources.structure_source(tmp_path, CFG, shared)
    assert not isinstance(result, ToolResult)
    assert result.counts == {SINGLE_IMPL: {}, PASSTHROUGH: {}, MIDDLE_MAN: {}}


# --- the real rules --------------------------------------------------------------

SAMPLE: Mapping[str, str] = {
    "pkg/store.py": (
        "from typing import Protocol\n\n\n"
        "class Store(Protocol):\n    def get(self, k): ...\n"
    ),
    "pkg/disk.py": (
        "from pkg.store import Store\n\n\n"
        "class DiskStore(Store):\n"
        "    def get(self, k):\n        return self.fs.get(k)\n\n"
        "    def put(self, k, v):\n        self.fs.put(k, v)\n\n"
        "    def size(self, k):\n        n = self.fs.size(k)\n        return n\n"
    ),
    "pkg/util.py": (
        "def first(a, b):\n    '''doc'''\n    return other(a, b)\n\n\n"
        "def swapped(a, b):\n    return other(b, a)\n\n\n"
        "def main():\n    return run()\n"
    ),
    "web/api.ts": (
        "export interface Api { get(k: string): number }\n"
        "export class Impl implements Api {\n"
        "  constructor() {}\n"
        "  get(k: string) { return this.b.get(k); }\n}\n"
        "export const wrap = (x: number) => inner(x);\n"
    ),
    "src/lib.rs": (
        "trait Run { fn run(&self, x: i32) -> i32; }\n"
        "struct S;\n"
        "impl Run for S { fn run(&self, x: i32) -> i32 { self.b.run(x) } }\n"
    ),
    "inc/shape.hpp": (
        "class Shape { public: virtual double area() const = 0; };\n"
        "class Circle : public Shape { double area() const override; };\n"
    ),
}


@ast_grep_needed
def test_rules_find_abstractions_and_forwarders(tmp_path: Path) -> None:
    for rel, text in SAMPLE.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    found = run_astgrep(tmp_path, sorted(SAMPLE), SGCONFIG)
    assert not isinstance(found, ToolResult), found.error
    assert single_impl(found, cfg_with()) == [
        "inc/shape.hpp::Shape",
        "pkg/store.py::Store",
        "src/lib.rs::Run",
        "web/api.ts::Api",
    ]
    funcs = [
        FunctionMetric(m.path, "f", 1, 2, m.line, m.line + 3)
        for m in found
        if m.rule.startswith(("arch-passthrough-", "arch-method-"))
    ]
    assert passthroughs(found, funcs) == {
        "pkg/disk.py": 2,
        "pkg/util.py": 1,
        "src/lib.rs": 1,
        "web/api.ts": 2,
    }
    assert middle_men(found, funcs) == ["pkg/disk.py::DiskStore"]


def test_rust_middle_man_identity_strips_generics() -> None:
    funcs = [fn("a.rs", 1), fn("a.rs", 4)]
    matches = [
        Match("arch-method-rust", "a.rs", 1, {"CLS": "Wrapper<T>"}),
        Match("arch-method-rust", "a.rs", 4, {"CLS": "Wrapper<T>"}),
        Match(
            "arch-passthrough-rust",
            "a.rs",
            1,
            {"PARAMS": "(&self)", "ARGS": "()", "CALLEE": "self.b.x"},
        ),
    ]
    assert middle_men(matches, funcs) == ["a.rs::Wrapper"]


def test_passthroughs_in_test_files_are_not_counted() -> None:
    funcs = [fn("pkg/a.py", 1), fn("tests/test_a.py", 1)]
    matches = [
        forwarder("pkg/a.py", 1, "(a)", "(a)"),
        forwarder("tests/test_a.py", 1, "(a)", "(a)"),
    ]
    counts = structure_counts(matches, funcs, cfg_with(), {"pkg/a.py"})
    assert counts[PASSTHROUGH] == {"pkg/a.py::<module>": 1}


FIXES: Mapping[str, str] = {
    "web/base.ts": (
        "export interface Api { get(k: string): number }\n"
        "export abstract class Base implements Api {\n"
        "  get(k: string) { return this.b.get(k); }\n"
        "  put(k: string) { return this.b.put(k); }\n"
        "}\n"
    ),
    "web/cb.ts": (
        "const items = [1];\n"
        "items.map(x => f(x));\n"
        "export const close = () => props.onClose();\n"
        "export const named = (x: number) => f(x);\n"
        "export async function wait(x: number) { return await g(x); }\n"
        "export async function wait2(x: number) { await g(x); }\n"
    ),
    "pkg/dec.py": (
        "class Box:\n"
        "    @property\n"
        "    def a(self):\n        return self.b.a()\n\n"
        "    @staticmethod\n"
        "    def s(x):\n        return f(x)\n\n"
        "    def plain(self, x):\n        y = 1\n        return f(y)\n\n"
        "    def c(self, x):\n        return f(x)  # trailing\n\n"
        "    async def w(self, x):\n        return await self.b.w(x)\n\n"
        "    async def v(self, x):\n        await self.b.v(x)\n"
    ),
    "src/fut.rs": (
        "struct S;\nimpl S { async fn a(&self, x: i32) -> i32 { self.b.a(x).await } }\n"
    ),
}


@ast_grep_needed
def test_rules_handle_abstract_classes_decorators_await_and_callbacks(
    tmp_path: Path,
) -> None:
    for rel, text in FIXES.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    found = run_astgrep(tmp_path, sorted(FIXES), SGCONFIG)
    assert not isinstance(found, ToolResult), found.error
    assert single_impl(found, cfg_with()) == ["web/base.ts::Api"]
    both = [m for m in found if m.rule == "arch-implements-ts"]
    assert [m.captures["NAME"] for m in both] == ["Base"]
    funcs = [
        FunctionMetric(m.path, "f", 1, 2, m.line, m.line + 3)
        for m in found
        if m.rule.startswith(("arch-passthrough-", "arch-method-"))
    ]
    assert passthroughs(found, funcs) == {
        "pkg/dec.py": 5,
        "src/fut.rs": 1,
        "web/base.ts": 2,
        "web/cb.ts": 4,
    }
    assert middle_men(found, funcs) == ["pkg/dec.py::Box", "web/base.ts::Base"]


CPP_FORWARDERS = {
    "inc/box.hpp": (
        "class Box {\n"
        " public:\n"
        "  int pass(int x) { return inner(x); }\n"
        "  void side(int x) { inner(x); }\n"
        "  int real(int x) { int y = x; return inner(y); }\n"
        "  Box(int x) : n_(x) {}\n"
        "  ~Box() { clear(); }\n"
        "  int operator+(int x) { return add(x); }\n"
        "  virtual int over(int x) override { return base(x); }\n"
        "};\n"
        "int Box::extra(int const& x) { return this->inner(std::forward<int>(x)); }\n"
        "int Box::set(int x) { src.set(std::move(x)); }\n"
        "void swap_args(int a, int b) { return swap(b, a); }\n"
        "int ns::free_fn(int x) { return fwd(x + 1); }\n"
    ),
}


@ast_grep_needed
def test_cpp_rules_find_forwarders_and_skip_near_misses(tmp_path: Path) -> None:
    for rel, text in CPP_FORWARDERS.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    found = run_astgrep(tmp_path, sorted(CPP_FORWARDERS), SGCONFIG)
    assert not isinstance(found, ToolResult), found.error
    funcs = [
        FunctionMetric(m.path, "f", 1, 2, m.line, m.line + 3)
        for m in found
        if m.rule.startswith(("arch-passthrough-", "arch-method-"))
    ]
    assert passthroughs(found, funcs) == {"inc/box.hpp": 4}
    assert middle_men(found, funcs) == ["inc/box.hpp::Box"]
    classes = sorted(
        m.captures.get("CLS", "") for m in found if m.rule.startswith("arch-method-")
    )
    assert classes == ["Box", "Box", "Box", "Box", "Box"]
