import json


def price(raw: str) -> int:
    return int(json.loads(raw)["price"])
