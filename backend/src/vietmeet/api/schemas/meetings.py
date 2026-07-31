from datetime import datetime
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


class MeetingListItemResponse(BaseModel):
    id: UUID
    title: str | None
    original_filename: str
    duration_seconds: float | None
    status: Literal["pending", "processing", "completed", "failed"]
    current_stage: str | None
    progress: int | None
    error_code: str | None
    error_message: str | None
    segment_count: int
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    processing_duration_seconds: float | None
    archived_at: datetime | None


class MeetingArchiveResponse(BaseModel):
    meeting_id: UUID
    archived_at: datetime | None


class TranscriptSegmentResponse(BaseModel):
    id: UUID
    sequence_number: int
    start_time: float
    end_time: float
    text: str
    original_text: str
    is_edited: bool
    updated_at: datetime


class TranscriptSegmentUpdateRequest(BaseModel):
    text: str


class MeetingTranscriptResponse(BaseModel):
    meeting_id: UUID
    language: str
    model: str
    segments: list[TranscriptSegmentResponse]
