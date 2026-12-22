import sys

from shop import api, core


def main() -> None:
    print(api.handle(sys.argv[1]), core.price(sys.argv[1]))
