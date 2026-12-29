from __future__ import annotations

from agent_practice_sprawl.readers.matches import Match
from agent_practice_sprawl.scope.signals import (
    module_capabilities,
    surface,
    surface_signal,
)


def match(rule: str, path: str, line: int = 1) -> Match:
    return Match(rule=rule, path=path, line=line, captures={})


def test_surface_counts_kinds_over_module_files_only() -> None:
    matches = [
        match("surface-export-python", "m/a.py"),
        match("surface-export-ts", "m/b.ts", 1),
        match("surface-export-tsx", "m/c.tsx"),
        match("surface-route", "m/a.py", 3),
        match("surface-cli-python", "m/a.py", 5),
        match("surface-cli-rust", "m/d.rs"),
        match("surface-pub", "m/d.rs", 2),
        match("surface-export-python", "other/x.py"),
        match("import-python", "m/a.py"),
    ]
    files = {"m/a.py", "m/b.ts", "m/c.tsx", "m/d.rs"}
    assert surface(files, matches) == {"export": 3, "route": 1, "cli": 2, "pub": 1}


def test_surface_excludes_files_the_caller_dropped() -> None:
    matches = [match("surface-pub", "m/gen.rs"), match("surface-pub", "m/a.rs")]
    assert surface({"m/a.rs"}, matches) == {"pub": 1}


def test_surface_growth_31_percent_fires_30_does_not() -> None:
    base = {"export": 100}
    fired, reason = surface_signal({"export": 131}, base)
    assert fired
    assert "131" in reason
    assert not surface_signal({"export": 130}, base)[0]
    assert not surface_signal({"export": 90}, base)[0]


def test_surface_signal_without_baseline_never_fires() -> None:
    assert not surface_signal({"export": 50, "route": 2}, None)[0]


def test_first_route_is_new_kind() -> None:
    fired, reason = surface_signal({"export": 10, "route": 1}, {"export": 10})
    assert fired
    assert "route" in reason
    fired, reason = surface_signal(
        {"export": 10, "route": 1}, {"export": 10, "route": 0}
    )
    assert fired
    assert "route" in reason
    assert not surface_signal({"export": 10, "route": 0}, {"export": 10})[0]


def test_surface_signal_from_empty_baseline_total() -> None:
    assert surface_signal({"export": 1}, {})[0]
    assert not surface_signal({}, {})[0]


def test_capabilities_union_over_files() -> None:
    caps = {"a.py": {"network"}, "b.py": {"database", "network"}, "c.py": {"ui"}}
    assert module_capabilities({"a.py", "b.py", "z.py"}, caps) == {
        "network",
        "database",
    }
    assert module_capabilities(set(), caps) == set()


def test_surface_growth_boundary_10_to_13_does_not_fire_14_does() -> None:
    assert not surface_signal({"export": 13}, {"export": 10})[0]
    assert surface_signal({"export": 14}, {"export": 10})[0]
