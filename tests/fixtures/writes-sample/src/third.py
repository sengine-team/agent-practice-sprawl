import requests
import pkg.state
from yaml import loader as ld


def third() -> None:
    requests.timeout = 1
    ld.x = 2
    pkg.state.y = 3
