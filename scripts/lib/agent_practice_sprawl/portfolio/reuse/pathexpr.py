"""Read the path a Python expression names, from the source alone.

Nothing is executed: the expression is parsed with ``ast`` and only a small
set of path-building forms is understood. An undeclared-link scan uses it on
``sys.path`` entries and ``importlib`` file loads.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from agent_practice_sprawl.portfolio.reuse.path_values import Scope, evaluate

if TYPE_CHECKING:
    from pathlib import Path


def _safe_evaluate(node: ast.expr, scope: Scope) -> Path | None:
    """``evaluate``, but an expression nested too deeply to read gives ``None``."""
    try:
        return evaluate(node, scope)
    except RecursionError:
        return None


def module_env(source: str, here: Path) -> dict[str, Path]:
    """Resolve the module-level ``NAME = <path expression>`` assignments, in order."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return {}
    scope = Scope(here, {})
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target, value = statement.targets[0], statement.value
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            target, value = statement.target, statement.value
        else:
            continue
        if not isinstance(target, ast.Name):
            continue
        named = _safe_evaluate(value, scope)
        if named is None:
            scope.env.pop(target.id, None)
        else:
            scope.env[target.id] = named
    return scope.env


def expression_path(expression: str, scope: Scope, root: Path) -> Path | None:
    """The absolute location a captured path expression names.

    A plain relative path is relative to the repo's root, where scripts run.
    An expression built on ``__file__`` is already absolute.
    """
    try:
        tree = ast.parse(f"({expression.strip()})", mode="eval")
    except (SyntaxError, ValueError, RecursionError):
        return None
    named = _safe_evaluate(tree.body, scope)
    if named is None:
        return None
    try:
        named = named.expanduser()
    except RuntimeError:
        return None  # no home folder to expand ~ against
    return named if named.is_absolute() else root / named
