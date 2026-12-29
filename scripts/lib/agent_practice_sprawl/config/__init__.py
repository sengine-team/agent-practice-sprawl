"""The repo configuration: its record types, its loader and the rule for declared imports."""

from agent_practice_sprawl.config.crossings import (
    declares_public_import as declares_public_import,
    is_residual_pair as is_residual_pair,
    layer_allows as layer_allows,
    residual_pair_id as residual_pair_id,
)
from agent_practice_sprawl.config.limits import (
    FULL_SECTION_SUFFIX as FULL_SECTION_SUFFIX,
    SMELL_SECTION_PREFIX as SMELL_SECTION_PREFIX,
)
from agent_practice_sprawl.config.load import (
    load_config as load_config,
    parse_config as parse_config,
    previous_config_message as previous_config_message,
)
from agent_practice_sprawl.config.model import (
    APP_CONSUMER as APP_CONSUMER,
    BOUNDARY_EDGE_SECTIONS as BOUNDARY_EDGE_SECTIONS,
    CAPABILITIES as CAPABILITIES,
    CHARTERLESS_MODULES as CHARTERLESS_MODULES,
    DEFAULT_MAX_EXPIRY_DAYS as DEFAULT_MAX_EXPIRY_DAYS,
    DEFAULT_MODULE_WARN_LINES as DEFAULT_MODULE_WARN_LINES,
    DEFAULT_PLAN_NEW_MODULES as DEFAULT_PLAN_NEW_MODULES,
    MIN_REASON_WORDS as MIN_REASON_WORDS,
    Config as Config,
    Contracts as Contracts,
    Exception_ as Exception_,
    HardLimits as HardLimits,
    Mode as Mode,
    Modshape as Modshape,
    Module as Module,
    Rejected as Rejected,
    Severity as Severity,
    SmellSeverity as SmellSeverity,
)
from agent_practice_sprawl.sidecar import ConfigError as ConfigError
from agent_practice_sprawl.target import (
    Target as Target,
    resolve_target as resolve_target,
)
