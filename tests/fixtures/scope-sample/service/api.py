"""Sample service: one import, one route, one CLI command, one export."""

from fastapi import FastAPI

__all__ = ["app"]

app = FastAPI()


@app.get("/health")
def health() -> str:
    return "ok"


def register(commands: object) -> None:
    commands.add_parser("serve")
