"""What an edit weakened in the config or the baseline since ``HEAD``."""

from agent_practice_sprawl.weakening.charter_diff import Weakening as Weakening
from agent_practice_sprawl.weakening.detection import (
    WeakeningReport as WeakeningReport,
    detect_weakenings as detect_weakenings,
    max_expiry_approved as max_expiry_approved,
    weakening_digest as weakening_digest,
    weakening_findings as weakening_findings,
)
from agent_practice_sprawl.weakening.split_check import ModuleSplit as ModuleSplit
from agent_practice_sprawl.weakening.split_report import (
    render_split_check as render_split_check,
)
from agent_practice_sprawl.weakening.splits import (
    format_split_note as format_split_note,
)
