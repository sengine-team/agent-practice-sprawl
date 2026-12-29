"""Which calls log the error being handled, and which log where nobody looks."""

from __future__ import annotations

import ast
import re
from typing import Final

_QUIET: Final = frozenset({"debug", "trace"})
"""Log levels that are off unless someone looks for the error already."""
_LOGGER: Final = re.compile(r"log(?:ger|ging)?$|^get_?logger$", re.IGNORECASE)


def _last_name(node: ast.expr) -> str:
    """``b`` for ``b``, ``a.b`` and ``a.b(...)``."""
    if isinstance(node, ast.Call):
        return _last_name(node.func)
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def logs_current(call: ast.Call) -> bool:
    """``logger.exception(...)``, ``exc_info=True`` or ``traceback.print_exc()``.

    These find the error themselves. ``future.exception()`` only returns the
    error of a task.
    """
    func = call.func
    if not isinstance(func, ast.Attribute):
        return False
    owner = _last_name(func.value)
    info = next((k.value for k in call.keywords if k.arg == "exc_info"), None)
    if isinstance(info, ast.Constant) and info.value:
        return True
    if func.attr == "print_exc":
        return owner == "traceback"
    return func.attr == "exception" and bool(_LOGGER.search(owner) and call.args)


def is_quiet(call: ast.Call) -> bool:
    """``log.debug(...)`` and ``log.log(logging.DEBUG, ...)``."""
    if not isinstance(call.func, ast.Attribute):
        return False
    level = call.func.attr
    if level == "log" and call.args:
        level = _last_name(call.args[0])
    return level.lower() in _QUIET
