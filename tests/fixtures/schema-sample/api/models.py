from pydantic import BaseModel, Field
import pydantic


class OrderModel(BaseModel):
    order_id: int
    count: int = Field(alias="qty")


class UserModel(pydantic.BaseModel):
    name: str


class Plain:
    a: int
