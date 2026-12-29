"""What a file's text says about ``module-cohesion``: how it starts, what it defines."""

from __future__ import annotations

import ast
import posixpath
import re
import tomllib
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence

_NAMED: Final = re.compile(
    r"(__main__|conftest|setup|manage|noxfile|asgi|wsgi)\.py"
    r"|.+\.config\.[cm]?[jt]s|.+\.d\.[cm]?ts"
)
_STARTS: Final = re.compile(
    r"""\A\#!|^if\s+(__name__\s*==\s*(["'])__main__\2|(["'])__main__\3\s*==\s*__name__)""",
    re.MULTILINE,
)
# A test runner's setup file, named in its config rather than imported.
_TEST_SETUP: Final = re.compile(
    r"(.*/)?((tests?|__tests__)/setup|setupTests)\.[cm]?[jt]sx?"
)
_DEFINITIONS: Final = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def started_by_name(path: str, read: Callable[[str], str]) -> bool:
    """A known file name, a ``#!`` line or a ``__main__`` guard."""
    if _NAMED.fullmatch(PurePosixPath(path).name) or _TEST_SETUP.fullmatch(path):
        return True
    return _STARTS.search(read(path)) is not None


def _table(value: object) -> dict[str, object]:
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def script_files(pyproject: str, roots: Sequence[str]) -> frozenset[str]:
    """The files that ``[project.scripts]`` and ``gui-scripts`` may start."""
    try:
        data = tomllib.loads(pyproject)
    except tomllib.TOMLDecodeError:
        return frozenset()
    project = _table(data.get("project"))
    tables = (project.get("scripts"), project.get("gui-scripts"))
    targets = [v for t in tables for v in _table(t).values()]
    stems = [
        posixpath.join(root, *v.partition(":")[0].strip().split("."))
        for v in targets
        if isinstance(v, str)
        for root in (*roots, "src", "")
    ]
    endings = (".py", "/__init__.py", "/__main__.py")
    return frozenset(f"{stem}{end}" for stem in stems for end in endings)


def has_own_code(text: str) -> bool:
    """Whether Python ``text`` defines a function or class, also inside ``if`` or ``try``.

    A dunder function, such as a lazy re-export's ``__getattr__``, is not one.
    Text that does not parse shows nothing.
    """
    try:
        todo: list[ast.AST] = [ast.parse(text)]
    except SyntaxError:
        return False
    while todo:
        node = todo.pop()
        if isinstance(node, _DEFINITIONS):
            if not node.name.startswith("__"):
                return True
        else:
            todo.extend(ast.iter_child_nodes(node))
    return False


def _loaded(nodes: Iterable[ast.AST]) -> set[str]:
    return {
        n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    }


def _annotation(node: ast.AST) -> ast.expr | None:
    if isinstance(node, ast.arg | ast.AnnAssign):
        return node.annotation
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return node.returns
    return None


def _quoted(annotation: ast.expr | None) -> Iterator[ast.expr]:
    """The expressions that an annotation writes as strings.

    The strings of ``Literal`` and the extra values of ``Annotated`` are data.
    """
    todo: list[ast.AST] = [] if annotation is None else [annotation]
    while todo:
        node = todo.pop()
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                yield ast.parse(node.value, mode="eval").body
            except SyntaxError:
                continue
        elif isinstance(node, ast.Subscript):
            todo.extend(_typed_parts(node))
        else:
            todo.extend(ast.iter_child_nodes(node))


def _typed_parts(node: ast.Subscript) -> list[ast.expr]:
    """The parts of a subscripted annotation that are types."""
    name = ast.unparse(node.value).rpartition(".")[2]
    if name == "Literal":
        return []
    if name == "Annotated" and isinstance(node.slice, ast.Tuple):
        return node.slice.elts[:1]
    return [node.value, node.slice]


def _names_read(node: ast.Import | ast.ImportFrom, loaded: set[str]) -> Iterator[str]:
    """The parts of the module and member names one import binds and ``loaded`` holds."""
    source = (node.module or "") if isinstance(node, ast.ImportFrom) else ""
    for alias in node.names:
        bound = alias.asname or alias.name.partition(".")[0]
        if alias.name == "*" or bound in loaded:
            yield from alias.name.split(".")
            yield from source.split(".")


def used_imports(text: str) -> frozenset[str]:
    """The module and member names of the imports that Python ``text`` reads.

    A star import binds names that cannot be told apart, so it gives ``*``.
    Text that does not parse reads nothing.
    """
    try:
        nodes = list(ast.walk(ast.parse(text)))
    except SyntaxError:
        return frozenset()
    loaded = _loaded(nodes)
    for node in nodes:
        for quoted in _quoted(_annotation(node)):
            loaded |= _loaded(ast.walk(quoted))
    imports = [n for n in nodes if isinstance(n, ast.Import | ast.ImportFrom)]
    return frozenset(name for n in imports for name in _names_read(n, loaded) if name)
