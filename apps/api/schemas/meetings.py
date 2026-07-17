from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class MeetingUploadResponse(BaseModel):
    meeting_id: UUID
    job_id: UUID
    status: Literal["pending"]
