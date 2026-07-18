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
    status: Literal["running"]
    stage: Literal["transcript_completed"]
    progress: Literal[70]
    transcript_segment_count: int
    audio: AudioMetadataResponse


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
