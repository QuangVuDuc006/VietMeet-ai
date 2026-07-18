from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class AudioMetadataResponse(BaseModel):
    duration_seconds: float
    sample_rate: int
    channels: int
    codec: str


class MeetingUploadResponse(BaseModel):
    meeting_id: UUID
    job_id: UUID
    status: Literal["processing"]
    stage: Literal["audio_preprocessed"]
    audio: AudioMetadataResponse
