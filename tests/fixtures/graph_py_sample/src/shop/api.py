from shop.core import price


def handle(raw: str) -> str:
    return str(price(raw))
