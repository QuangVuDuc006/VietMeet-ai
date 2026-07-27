import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from vietmeet.api.core.config import Settings, get_settings
from vietmeet.api.core.database import get_db
from vietmeet.api.core.errors import APIError
from vietmeet.api.models import (
    Meeting,
    MeetingStatus,
    ProcessingJob,
    ProcessingJobStatus,
    TranscriptSegment,
)
from vietmeet.api.schemas.meetings import (
    MeetingTranscriptResponse,
    MeetingUploadResponse,
    TranscriptSegmentResponse,
)
from vietmeet.audio.upload import store_validated_audio

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/meetings", tags=["meetings"])


@router.post("", response_model=MeetingUploadResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_meeting(
    file: Annotated[UploadFile, File(description="WAV, MP3, or M4A audio")],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    response: Response,
    title: Annotated[str | None, Form(max_length=255)] = None,
) -> MeetingUploadResponse:
    """Store a validated upload and enqueue processing without running FFmpeg or STT."""

    try:
        stored_audio = await store_validated_audio(
            file=file,
            upload_directory=settings.upload_directory,
            max_bytes=settings.max_upload_size_bytes,
            ffprobe_binary=settings.ffprobe_binary,
        )
    finally:
        await file.close()

    meeting = Meeting(
        title=title,
        original_filename=stored_audio.original_filename,
        audio_path=stored_audio.relative_path,
        duration_seconds=stored_audio.duration_seconds,
        language="vi",
        status=MeetingStatus.PENDING,
    )
    job = ProcessingJob(
        meeting=meeting,
        status=ProcessingJobStatus.PENDING,
        stage="queued",
        progress=0,
    )
    try:
        db.add_all([meeting, job])
        db.commit()
    except Exception as exc:
        db.rollback()
        stored_audio.absolute_path.unlink(missing_ok=True)
        logger.exception("Failed to create database records for an uploaded meeting")
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "meeting_creation_failed",
            "The meeting could not be created.",
        ) from exc

    response.headers["Location"] = f"/api/v1/jobs/{job.id}"
    response.headers["Cache-Control"] = "no-store"
    return MeetingUploadResponse(
        meeting_id=meeting.id,
        job_id=job.id,
        status="pending",
        stage="queued",
        progress=0,
    )


@router.get("/{meeting_id}/transcript", response_model=MeetingTranscriptResponse)
def get_meeting_transcript(
    meeting_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> MeetingTranscriptResponse:
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise APIError(
            status.HTTP_404_NOT_FOUND,
            "meeting_not_found",
            "The meeting was not found.",
        )
    if meeting.status is MeetingStatus.FAILED:
        raise APIError(
            status.HTTP_409_CONFLICT,
            "transcript_unavailable",
            "The transcript is unavailable because processing failed.",
        )
    if (
        meeting.status is not MeetingStatus.COMPLETED
        or meeting.transcription_completed_at is None
        or not meeting.transcription_model
    ):
        raise APIError(
            status.HTTP_409_CONFLICT,
            "transcript_not_ready",
            "The transcript is not ready.",
        )

    segments = db.scalars(
        select(TranscriptSegment)
        .where(TranscriptSegment.meeting_id == meeting.id)
        .order_by(TranscriptSegment.sequence_number)
    ).all()
    if not segments:
        terminal_job = db.scalar(
            select(ProcessingJob)
            .where(ProcessingJob.meeting_id == meeting.id)
            .order_by(ProcessingJob.created_at.desc(), ProcessingJob.id.desc())
            .limit(1)
        )
        if (
            terminal_job is None
            or terminal_job.status is not ProcessingJobStatus.COMPLETED
            or terminal_job.stage != "no_speech"
        ):
            raise APIError(
                status.HTTP_409_CONFLICT,
                "transcript_not_ready",
                "The transcript is not ready.",
            )

    return MeetingTranscriptResponse(
        meeting_id=meeting.id,
        language=meeting.language,
        model=meeting.transcription_model,
        segments=[
            TranscriptSegmentResponse(
                sequence_number=segment.sequence_number,
                start_time=segment.start_time,
                end_time=segment.end_time,
                text=segment.text,
            )
            for segment in segments
        ],
    )
