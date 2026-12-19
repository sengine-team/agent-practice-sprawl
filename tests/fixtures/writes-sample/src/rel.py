from . import missing
from .pkg import state
from .pkg.missing import gone


def rel() -> None:
    missing.x = 1
    state.y = 2
    gone.q = 3
