"""The files a package.json entry can resolve to."""

from __future__ import annotations

import posixpath
from typing import TYPE_CHECKING, NamedTuple

from agent_practice_sprawl.contracts.ts_layout import SCRIPTS, is_script
from agent_practice_sprawl.jsonshape import is_list, is_object

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterator, Mapping, Sequence


class Alternative(NamedTuple):
    """Paths, any of which will do, behind one subpath under some conditions."""

    label: str
    subpath: str
    paths: tuple[str, ...]


def entry_alternatives(manifest: Mapping[str, object]) -> Iterator[Alternative]:
    """The ``exports`` alternatives, then the ones the older fields name."""
    exports = manifest.get("exports")
    if is_object(exports) and all(key.startswith(".") for key in exports):
        for subpath, value in exports.items():
            yield from _conditions(subpath, value, ())
    elif exports is not None:
        yield from _conditions(".", exports, ())
    yield from _types_versions(manifest.get("typesVersions"))
    yield from _fields(manifest, has_exports=exports is not None)


def _chosen_keys(conditions: Collection[str]) -> list[str]:
    """The conditions to follow: only the ``types`` ones when there is one."""
    if "types" not in conditions:
        return list(conditions)
    return [key for key in conditions if key.split("@")[0] == "types"]


def _conditions(
    subpath: str, value: object, chosen: tuple[str, ...]
) -> Iterator[Alternative]:
    """One alternative per condition; a ``types`` condition answers for its siblings.

    Versioned ``types@`` conditions stay apart. The strings of a fallback list
    are one alternative; conditions nested in it keep their own labels. Targets
    that are not code, such as stylesheets and ``./LICENSE``, are left out.
    """
    if is_object(value):
        for key in _chosen_keys(value):
            under = chosen if key == "types" else (*chosen, key)
            yield from _conditions(subpath, value[key], under)
        return
    items = value if is_list(value) else [value]
    for item in items:
        if is_object(item) or is_list(item):
            yield from _conditions(subpath, item, chosen)
    if paths := _targets(items, _is_code_target):
        suffix = f" ({'.'.join(chosen)})" if chosen else ""
        yield Alternative(f"exports {subpath}{suffix}", subpath, paths)


def _targets(
    items: Sequence[object], is_code: Callable[[str], bool]
) -> tuple[str, ...]:
    return tuple(
        posixpath.normpath(item)
        for item in items
        if isinstance(item, str) and is_code(item)
    )


def _types_versions(versions: object) -> Iterator[Alternative]:
    """The redirects ``typesVersions`` gives each TypeScript range."""
    if not is_object(versions):
        return
    for wanted, redirects in versions.items():
        if not is_object(redirects):
            continue
        for name, targets in redirects.items():
            subpath = name if name == "." else f"./{name}"
            if paths := _targets(targets if is_list(targets) else [], is_script):
                label = f"typesVersions {wanted} {subpath}"
                yield Alternative(label, subpath, paths)


def _fields(
    manifest: Mapping[str, object], *, has_exports: bool
) -> Iterator[Alternative]:
    """``types`` or ``typings``; with neither and no ``exports``, the older fields."""
    for field in ("types", "typings"):
        if isinstance(value := manifest.get(field), str):
            yield Alternative(field, ".", (posixpath.normpath(value),))
            return
    if has_exports:
        return
    legacy = {
        field: value
        for field in ("main", "module")
        if isinstance(value := manifest.get(field), str)
    }
    if not legacy and "typesVersions" not in manifest:
        legacy = {"index": "index.js"}
    for field, value in legacy.items():
        if is_script(path := posixpath.normpath(value)):
            yield Alternative(field, ".", (path,))


def _is_code_target(target: str) -> bool:
    """Whether an ``exports`` target is code; unlike ``main`` it names its file."""
    suffix = posixpath.splitext(target)[1]
    return suffix in SCRIPTS or (not suffix and target.endswith("*"))
