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
    status: Literal["pending"]
    stage: Literal["queued"]
    progress: Literal[0]


class TranscriptSegmentResponse(BaseModel):
    sequence_number: int
    start_time: float
    end_time: float
    text: str


class MeetingTranscriptResponse(BaseModel):
    meeting_id: UUID
    language: str
    model: str
    segments: list[TranscriptSegmentResponse]
