from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from agent_practice_sprawl.config import Config, Module
from agent_practice_sprawl.config.model import Hygiene
from agent_practice_sprawl.readers.graph import FileEdge
from agent_practice_sprawl.scope.clustering import (
    big_cluster_count,
    cluster_signal,
    clusters,
    trivial_inits,
)
from agent_practice_sprawl.scope.prefixes import prefix_groups
from agent_practice_sprawl.scope.signals import consumers_by_module

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


def make_cfg(*modules: Module) -> Config:
    return Config(
        mode="observe",
        source=("**",),
        tests=(),
        modules=modules,
        cyclomatic_limit=15,
        warn_lines=800,
        dup_min_lines=12,
        rejected=(),
        boundaries=(),
        hygiene=Hygiene(
            require_files=(), pytest_timeout=False, max_unpushed_commits=None
        ),
    )


def module(name: str, *paths: str) -> Module:
    return Module(name=name, paths=paths, budget_lines=0, reason="test")


def edge(importer: str, imported: str) -> FileEdge:
    return FileEdge(importer=importer, imported=imported)


def names(prefix: str, count: int, suffix: str = ".py") -> list[str]:
    return [f"{prefix}{i}{suffix}" for i in range(count)]


CFG = make_cfg(module("m", "**"))


def island(files: Sequence[str]) -> list[FileEdge]:
    return [edge(files[0], other) for other in files[1:]]


def test_two_islands_of_three_files_gives_two_clusters() -> None:
    a, b = names("a", 3), names("b", 3, ".ts")
    got = clusters("m", [*a, *b], [*island(a), *island(b)], CFG)
    assert sorted(sorted(c) for c in got) == [sorted(a), sorted(b)]


def test_isolated_files_and_other_languages() -> None:
    got = clusters("m", ["x.py", "y.py", "z.rs", "w.sh"], [], CFG)
    assert sorted(sorted(c) for c in got) == [["x.py"], ["y.py"]]


def test_unpackaged_python_files_are_left_out_of_clusters() -> None:
    files = ["lib/a.py", "lib/b.py", "lib/c.py", "pkg/x.py", "pkg/y.py"]
    only = clusters("m", files[:3], [], CFG, unpackaged=files[:3])
    assert only == []
    mixed = clusters(
        "m", files, [edge("pkg/x.py", "pkg/y.py")], CFG, unpackaged=files[:3]
    )
    assert [sorted(c) for c in mixed] == [["pkg/x.py", "pkg/y.py"]]


def test_unpackaged_files_still_form_prefix_groups() -> None:
    zeta = [f"lib/zeta_{n}.py" for n in "abc"]
    alpha = [f"lib/alpha_{n}.py" for n in "abc"]
    got = prefix_groups([*zeta, *alpha], [], unpackaged=[*zeta, *alpha])
    assert got == [("lib/alpha", alpha), ("lib/zeta", zeta)]


def test_import_check_skips_unpackaged_files() -> None:
    zeta = [f"lib/zeta_{n}.py" for n in "abc"]
    alpha = [f"lib/alpha_{n}.py" for n in "abc"]
    linked = [edge(zeta[0], alpha[0])]
    assert prefix_groups([*zeta, *alpha], linked) == []
    assert len(prefix_groups([*zeta, *alpha], linked, unpackaged=zeta)) == 2


def test_ratio_rule_needs_five_files() -> None:
    four = [frozenset({f"f{i}.py"}) for i in range(4)]
    assert cluster_signal(four, None)[0] is False
    five = [frozenset({f"f{i}.py"}) for i in range(5)]
    assert cluster_signal(five, None)[0] is True
    one_cluster = [frozenset(names("f", 6))]
    assert cluster_signal(one_cluster, None)[0] is False
    # exactly 0.2 does not fire (above 0.2 needed)
    ten = [frozenset(names("a", 5)), frozenset(names("b", 5))]
    assert cluster_signal(ten, None)[0] is False
    mixed = [frozenset(names("a", 4)), frozenset(names("b", 4)), frozenset({"c.py"})]
    assert cluster_signal(mixed, None)[0] is True


def test_new_cluster_of_three_fires_against_baseline() -> None:
    cl = [frozenset(names("a", 9)), frozenset(names("b", 3))]
    assert big_cluster_count(cl) == 2
    fired, reason = cluster_signal(cl, 1)
    assert fired is True
    assert "up from 1" in reason
    assert cluster_signal(cl, 2)[0] is False


def test_extra_single_file_cluster_does_not_fire_against_baseline() -> None:
    cl = [frozenset(names("a", 20)), frozenset({"lone.py"})]
    assert big_cluster_count(cl) == 1
    assert cluster_signal(cl, 1)[0] is False
    small = [frozenset(names("a", 2)), frozenset(names("b", 2))]
    assert cluster_signal(small, 0)[0] is False


def test_dot_stems_have_no_prefix() -> None:
    files = [".a_x.py", ".a_y.py", ".a_z.py"]
    assert prefix_groups(files, []) == []


def test_single_file_module_skips() -> None:
    assert cluster_signal([frozenset({"a.py"})], None)[0] is False
    fired, reason = cluster_signal([], 0)
    assert fired is False
    assert reason
    assert clusters("m", ["a.rs"], [], CFG) == []


def test_consumers_from_edges() -> None:
    cfg = make_cfg(module("a", "a/**"), module("b", "b/**"))
    edges = [
        edge("b/x.py", "a/y.py"),
        edge("a/z.py", "a/y.py"),
        edge("loose.py", "a/y.py"),
        edge("a/y.py", "b/x.py"),
    ]
    assert consumers_by_module(edges, cfg) == {"a": {"b", "unassigned"}, "b": {"a"}}


def test_prefix_groups_art_example() -> None:
    files = [
        "src/art_generation_a.py",
        "src/art_generation_b.py",
        "src/art_generation_c.py",
        "src/comfy_x.py",
        "src/comfy_y.py",
        "src/comfy_z.py",
        "src/plain.py",
        "src/sub/art_q.py",
    ]
    got = prefix_groups(files, [])
    assert [p for p, _ in got] == ["src/art", "src/comfy"]
    assert got[0][1] == files[:3]


def test_prefix_groups_dropped_when_groups_import_each_other() -> None:
    files = names("art_", 3) + names("comfy-", 3) + names("zed_", 3)
    got = prefix_groups(files, [edge("art_0.py", "comfy-1.py")])
    assert [p for p, _ in got] == ["zed"]
    inside = prefix_groups(files, [edge("art_0.py", "art_1.py")])
    assert [p for p, _ in inside] == ["art", "comfy", "zed"]


def test_generated_globs_excluded() -> None:
    cfg = replace(CFG, generated=("gen/**",), vendor=("vendor/**",))
    files = ["a.py", "gen/b.py", "vendor/c.py", "d.py"]
    got = clusters("m", files, [edge("a.py", "gen/b.py")], cfg)
    assert sorted(sorted(c) for c in got) == [["a.py"], ["d.py"]]
    edges = [edge("gen/b.py", "a.py"), edge("a.py", "vendor/c.py")]
    assert consumers_by_module(edges, cfg) == {}


def test_one_cluster_of_three_against_baseline_zero_is_healthy() -> None:
    one = [frozenset(names("a", 3))]
    assert cluster_signal(one, 0)[0] is False
    two = [frozenset(names("a", 3)), frozenset(names("b", 3))]
    assert cluster_signal(two, 0)[0] is True
    assert cluster_signal(two, 1)[0] is True


TRIVIAL_INIT_BODIES = (
    "",
    '"""Package docs."""\n',
    "# only a comment\n",
    '__all__ = ["a"]\n',
    '__all__ = ["a"]\n__all__ += ["b"]\n',
    "from __future__ import annotations\n",
    '"""Docs."""\nfrom __future__ import annotations\n__all__: list[str] = []\n',
)
REAL_INIT_BODIES = (
    "from .a import thing\n",
    "VALUE = 1\n",
    "def f() -> None: ...\n",
    "import os\n",
    "def broken(:\n",
)


def write_inits(root: Path, bodies: Sequence[str]) -> list[str]:
    paths: list[str] = []
    for i, body in enumerate(bodies):
        path = f"p{i}/__init__.py"
        (root / path).parent.mkdir()
        (root / path).write_text(body)
        paths.append(path)
    return paths


def test_empty_style_init_files_are_trivial(tmp_path: Path) -> None:
    paths = write_inits(tmp_path, TRIVIAL_INIT_BODIES)
    assert trivial_inits(tmp_path, paths) == set(paths)


def test_init_files_with_real_code_are_not_trivial(tmp_path: Path) -> None:
    paths = write_inits(tmp_path, REAL_INIT_BODIES)
    other = ["mod.py", "missing/__init__.py"]
    assert trivial_inits(tmp_path, [*paths, *other]) == set()


def test_trivial_init_is_not_a_cluster() -> None:
    files = ["p/__init__.py", "q/__init__.py", "a.py"]
    got = clusters("m", files, [], CFG, unpackaged=files[:2])
    assert [sorted(c) for c in got] == [["a.py"]]
    counted = clusters("m", files, [], CFG)
    assert len(counted) == 3
