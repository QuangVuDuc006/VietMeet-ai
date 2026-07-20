from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class JobErrorResponse(BaseModel):
    code: str
    message: str


class JobStatusResponse(BaseModel):
    job_id: UUID
    meeting_id: UUID
    status: Literal["pending", "running", "completed", "failed"]
    stage: str
    progress: int
    error: JobErrorResponse | None
