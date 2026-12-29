from __future__ import annotations

import importlib


def test_adrtrace_modules_import() -> None:
    for name in ("trace", "trace_ids"):
        assert importlib.import_module(
            f"agent_practice_sprawl.decisions.{name}"
        ).__doc__
