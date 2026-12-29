"""Cross-module private-symbol access and deprecation attributes (plan 2026-12-18-cycle-scc-private-access)."""

from agent_practice_sprawl.privacy.access import (
    PRIVATE_ACCESS as PRIVATE_ACCESS,
    private_access as private_access,
)
from agent_practice_sprawl.privacy.deprecations import (
    DEPRECATIONS as DEPRECATIONS,
    deprecation_counts as deprecation_counts,
)
