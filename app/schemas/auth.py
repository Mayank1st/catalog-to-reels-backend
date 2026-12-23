from typing import Literal

from pydantic import BaseModel


class Credentials(BaseModel):
    username: str
    password: str


class Me(BaseModel):
    username: str
    brand_name: str
    mode: Literal["fake", "live"]
