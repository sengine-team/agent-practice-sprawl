from pydantic import BaseModel


class Status(BaseModel):
    open: bool
