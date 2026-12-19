from . import missing
from .pkg import state


def rel() -> None:
    missing.x = 1
    state.y = 2
