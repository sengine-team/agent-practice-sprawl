from __future__ import annotations

import importlib


def test_contracts_package_imports() -> None:
    assert importlib.import_module("agent_practice_sprawl.contracts").__doc__
