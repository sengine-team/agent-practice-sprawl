import pytest
from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.config.charters import CHARTER_KEYS
from agent_practice_sprawl.config.model import Modshape
from agent_practice_sprawl.sidecar import ConfigError

BASE = """
[growth]
mode = "enforce"
source = ["src/**"]
"""
MODULE = """
[[module]]
name = "pkg.a"
paths = ["src/a/**"]
budget_lines = 10
reason = "test module"
"""


def _load(text: str) -> Config:
    return parse_config(BASE + text)


def test_new_charter_keys_are_listed() -> None:
    assert {"max_fan_in", "max_fan_out", "entry"} <= set(CHARTER_KEYS)


def test_defaults_when_unset() -> None:
    cfg = _load(MODULE)
    assert cfg.modshape == Modshape(12, 8, 15, 0.5, 80, 0.5)
    module = cfg.modules[0]
    assert (module.max_fan_in, module.max_fan_out, module.entry) == (None, None, False)


def test_module_limits_and_table_parse() -> None:
    text = MODULE + "max_fan_in = 3\nmax_fan_out = 4\nentry = true\n"
    text += "\n[modshape]\nmax_fan_in = 20\nmin_depth = 10\nmax_forwarding = 0.25\nmin_cohesion = 1\n"
    cfg = _load(text)
    module = cfg.modules[0]
    assert (module.max_fan_in, module.max_fan_out, module.entry) == (3, 4, True)
    assert cfg.modshape == Modshape(20, 8, 10, 0.25, 80, 1.0)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (MODULE + "max_fan_in = -1\n", "must not be negative"),
        (MODULE + "max_fan_out = true\n", "must be an integer"),
        (MODULE + 'entry = "yes"\n', "must be true or false"),
        ("[modshape]\nmax_forwarding = 1.5\n", "from 0 to 1"),
        ("[modshape]\nmin_cohesion = true\n", "from 0 to 1"),
        ("[modshape]\nbogus = 1\n", "bogus"),
    ],
)
def test_bad_values_are_rejected(text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        _ = _load(text)
