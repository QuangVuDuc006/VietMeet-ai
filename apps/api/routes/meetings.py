import logging
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from sqlalchemy.orm import Session

from apps.api.core.config import Settings, get_settings
from apps.api.core.database import get_db
from apps.api.core.errors import APIError
from apps.api.models import Meeting, MeetingStatus, ProcessingJob, ProcessingJobStatus
from apps.api.schemas.meetings import MeetingUploadResponse
from services.audio.upload import store_validated_audio

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/meetings", tags=["meetings"])


@router.post("", response_model=MeetingUploadResponse, status_code=status.HTTP_201_CREATED)
async def create_meeting(
    file: Annotated[UploadFile, File(description="WAV, MP3, or M4A audio")],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    title: Annotated[str | None, Form(max_length=255)] = None,
) -> MeetingUploadResponse:
    """Store and validate audio, then atomically create its meeting and processing job."""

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
        stage="uploaded",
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

    return MeetingUploadResponse(
        meeting_id=meeting.id,
        job_id=job.id,
        status="pending",
    )
