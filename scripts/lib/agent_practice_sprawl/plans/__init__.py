"""Plan lint: the budget block a plan must carry, and what the plan may change."""

from agent_practice_sprawl.plans.budget import (
    APPROVAL_VALID as APPROVAL_VALID,
    BUDGET_COLUMNS as BUDGET_COLUMNS,
    BUDGET_HEADING as BUDGET_HEADING,
    BUDGET_ROWS as BUDGET_ROWS,
    NEW_MODULES_ROW as NEW_MODULES_ROW,
)
from agent_practice_sprawl.plans.lint import (
    PLAN_NOTE_KEY as PLAN_NOTE_KEY,
    all_plans as all_plans,
    branch_base as branch_base,
    plan_findings as plan_findings,
)
from agent_practice_sprawl.plans.markdown import (
    Section as Section,
    find_section as find_section,
    split_sections as split_sections,
    unfenced as unfenced,
)
from agent_practice_sprawl.plans.modules import (
    MODULE_BUDGETS_HEADING as MODULE_BUDGETS_HEADING,
    budget_rows as budget_rows,
    git_files as git_files,
    measured_lines as measured_lines,
    plan_units as plan_units,
)
from agent_practice_sprawl.plans.tables import (
    clean as clean,
    number as number,
    table_rows as table_rows,
    words as words,
)
