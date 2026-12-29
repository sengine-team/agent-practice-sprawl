"""Plan 5: finding code that reuse can replace. Core files only register these."""

from agent_practice_sprawl.reuse.license_table import (
    LicenseTable as LicenseTable,
    load_table as load_table,
)
from agent_practice_sprawl.reuse.licenses import license_rows as license_rows
from agent_practice_sprawl.reuse.registry import (
    reuse_detail as reuse_detail,
    reuse_sources as reuse_sources,
)
from agent_practice_sprawl.reuse.spdx import judge as judge
