"""Which module owns the attribute a write sets."""

from __future__ import annotations

import posixpath
import re
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.writes.bindings import NSIMPORT, USE
from agent_practice_sprawl.writes.cpp_names import ATTRIBUTE, OBJECT
from agent_practice_sprawl.writes.python_modules import python_repo_module
from agent_practice_sprawl.writes.rust_paths import (
    rust_absolute,
    rust_module,
    rust_target,
)

if TYPE_CHECKING:
    from collections.abc import Collection

    from agent_practice_sprawl.readers.matches import Match
    from agent_practice_sprawl.writes.file_context import FileContext
_JS_SUFFIXES: Final = tuple(f".{m}{x}s" for m in ("", "c", "m") for x in "jt")
_TS_SUFFIXES: Final = (".d.ts", ".tsx", ".jsx", *_JS_SUFFIXES)


def _python_owner(match: Match, context: FileContext) -> str | None:
    obj = match.captures.get(OBJECT, "")
    head = obj.partition(".")[0]
    binding = context.lexical.resolve(match, head, obj=obj)
    if binding is None:
        return None
    kind, bound, source = binding
    owner = obj if kind == "plain" else bound + obj[len(head) :]
    files, roots = context.repo.files, context.repo.python_roots
    known = python_repo_module(bound, match.path, files, roots) or (
        source != bound
        and python_repo_module(source, match.path, files, roots, namespace=False)
    )
    return owner if known else None


def rust_owner(
    match: Match, obj: str, name: str, context: FileContext
) -> tuple[str, str] | None:
    """The module and the declaring file of another file's static."""
    segments = [*obj.split("::"), name] if obj else [name]
    if segments[0] not in {"crate", "self", "super"}:
        binding = context.lexical.resolve(match, segments[0])
        if binding is None or binding[0] != USE:
            return None
        segments = binding[1].split("::") + segments[1:]
    span = match.byte_range
    if (span is None or context.lexical.missing_scope) and segments[0] != "crate":
        return None
    around = [*context.lexical.scopes.around(span)] if span else []
    inline = [role[7:] for _, role in reversed(around) if role.startswith("module:")]
    segments = rust_absolute(segments, [*rust_module(context.path), *inline])
    target = rust_target(context.path, context.repo.files)
    declared = context.repo.rust_statics.get((target, "::".join(segments)))
    if declared is None or declared == context.path:
        return None
    module = "::".join(segments[:-1])
    return (module, declared) if module else None


def attr_target(match: Match, language: str, context: FileContext) -> str | None:
    """The module a reported attribute write changes, if identifiable."""
    obj = match.captures.get(OBJECT, "")
    attribute = match.captures.get(ATTRIBUTE, "")
    if language == "python":
        return _python_owner(match, context)
    if language in {"ts", "tsx"}:
        binding = context.lexical.resolve_ts(match.byte_range, obj)
        if binding is None or binding[0] != NSIMPORT:
            return None
        return _ts_module(binding[1], match.path, context.repo.files)
    if language == "cpp":
        qualified = f"{obj}::{attribute}" if obj else attribute
        definers = context.repo.cpp_vars.get(qualified, frozenset())
        if not definers or match.path in definers:
            return None
        return qualified.rsplit("::", 1)[0] or None
    return obj or None


def _ts_module(source: str, importer: str, files: Collection[str]) -> str | None:
    """The repo file a relative TypeScript import names, without its suffix."""
    stem = posixpath.normpath(posixpath.join(posixpath.dirname(importer), source))
    if stem.startswith("../") or stem == "..":
        return None
    base = re.sub(r"\.(js|jsx|mjs|cjs|ts|tsx|mts|cts)$", "", stem)
    for suffix in _TS_SUFFIXES:
        if f"{base}{suffix}" in files or f"{base}/index{suffix}" in files:
            return stem
    return None
