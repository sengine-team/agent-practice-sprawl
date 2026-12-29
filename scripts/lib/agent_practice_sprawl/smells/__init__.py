"""Code smells: the catalogue and one producer per tool."""

from agent_practice_sprawl.smells.astgrep_rules import astgrep_smells as astgrep_smells
from agent_practice_sprawl.smells.catalogue import (
    CATALOGUE_PATH as CATALOGUE_PATH,
    SECTION_PREFIX as SECTION_PREFIX,
    Smell as Smell,
    load_catalogue as load_catalogue,
    smell_of as smell_of,
)
from agent_practice_sprawl.smells.combine import (
    ASTGREP_SOURCE as ASTGREP_SOURCE,
    COMBINED as COMBINED,
    FUNCTIONS_SOURCE as FUNCTIONS_SOURCE,
    PRESENT_KEY as PRESENT_KEY,
    PRODUCERS as PRODUCERS,
    PYTHON_SOURCE as PYTHON_SOURCE,
    TS_SOURCE as TS_SOURCE,
    combine_smells as combine_smells,
)
from agent_practice_sprawl.smells.common import (
    LANGUAGE_SUFFIXES as LANGUAGE_SUFFIXES,
    Counts as Counts,
    function_smells as function_smells,
)
from agent_practice_sprawl.smells.python import (
    COMPLEXIPY as COMPLEXIPY,
    PYDOCLINT as PYDOCLINT,
    RUFF as RUFF,
    UnparsedFiles as UnparsedFiles,
    python_smells as python_smells,
)
from agent_practice_sprawl.smells.typescript import ts_smells as ts_smells
