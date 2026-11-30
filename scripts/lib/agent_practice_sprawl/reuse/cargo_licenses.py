"""``cargo metadata`` output as the licenses of the crates a workspace ships.

Only normal and build dependency edges are followed from the workspace members,
so a crate reached only through ``dev-dependencies`` is left out.
"""

from __future__ import annotations

import json

from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.reuse.license_parsers import license_text
from agent_practice_sprawl.reuse.manifests import ident


def _shipped_edge(dep: object) -> bool:
    """True for a ``resolve`` edge with a normal or build kind; ``dev`` only does not ship."""
    kinds = dep.get("dep_kinds") if is_object(dep) else None
    if not is_list(kinds) or not kinds:
        return True
    return any(is_object(kind) and kind.get("kind") != "dev" for kind in kinds)


def _edges(nodes: list[object]) -> dict[str, list[str]]:
    edges: dict[str, list[str]] = {}
    for node in nodes:
        if not is_object(node) or not isinstance(node.get("id"), str):
            continue
        deps = node.get("deps")
        edges[str(node["id"])] = [
            str(dep["pkg"])
            for dep in (deps if is_list(deps) else [])
            if is_object(dep) and isinstance(dep.get("pkg"), str) and _shipped_edge(dep)
        ]
    return edges


def _cargo_shipped(data: dict[str, object]) -> set[str] | None:
    """Package ids reached from the workspace over normal and build edges.

    ``None`` when the output has no ``resolve`` graph, so nothing can be left out.
    """
    resolve, members = data.get("resolve"), data.get("workspace_members")
    nodes = resolve.get("nodes") if is_object(resolve) else None
    if not is_list(nodes) or not is_list(members):
        return None
    edges = _edges(nodes)
    seen: set[str] = set()
    todo = [str(member) for member in members]
    while todo:
        current = todo.pop()
        if current not in seen:
            seen.add(current)
            todo.extend(edges.get(current, []))
    return seen


def parse_cargo_metadata(text: str) -> dict[str, str]:
    """``cargo metadata`` output as ``rust:<crate>`` to license, shipped registry crates only."""
    data: object = json.loads(text)
    packages = data.get("packages") if is_object(data) else None
    if not is_object(data) or not is_list(packages):
        raise ValueError("no packages")
    shipped = _cargo_shipped(data)
    found: dict[str, str] = {}
    for package in packages:
        if not is_object(package) or not package.get("source"):
            continue
        name = package.get("name")
        if isinstance(name, str) and (shipped is None or package.get("id") in shipped):
            found[ident("rust", name)] = license_text(package.get("license"))
    return found
