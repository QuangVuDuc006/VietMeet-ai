from typing import Literal

from pydantic import BaseModel


class RootResponse(BaseModel):
    name: str
    version: str


class HealthResponse(BaseModel):
    status: Literal["ok"]
