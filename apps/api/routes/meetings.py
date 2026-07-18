import asyncio
import logging
import time
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from sqlalchemy.orm import Session

from apps.api.core.config import Settings, get_settings
from apps.api.core.database import get_db
from apps.api.core.errors import APIError
from apps.api.models import Meeting, MeetingStatus, ProcessingJob, ProcessingJobStatus
from apps.api.schemas.meetings import AudioMetadataResponse, MeetingUploadResponse
from services.audio.preprocessing import AudioPreprocessingError, AudioPreprocessor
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
    """Store, validate, and convert private audio to a canonical WAV."""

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
        status=MeetingStatus.PROCESSING,
    )
    job = ProcessingJob(
        meeting=meeting,
        status=ProcessingJobStatus.RUNNING,
        stage="audio_preprocessing",
        progress=10,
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

    meeting_id = meeting.id
    job_id = job.id
    processed_root = settings.processed_audio_directory.expanduser().resolve()
    processed_path = processed_root / f"{meeting_id}.wav"
    preprocessor = AudioPreprocessor(
        ffmpeg_binary=settings.ffmpeg_binary,
        ffprobe_binary=settings.ffprobe_binary,
        timeout_seconds=settings.ffmpeg_timeout_seconds,
        max_duration_seconds=settings.max_audio_duration_seconds,
    )
    started_at = time.monotonic()
    logger.info("Audio preprocessing started meeting_id=%s job_id=%s", meeting_id, job_id)

    try:
        processed = await asyncio.to_thread(
            preprocessor.preprocess,
            stored_audio.absolute_path,
            processed_path,
        )
    except AudioPreprocessingError as exc:
        try:
            db.rollback()
            meeting.status = MeetingStatus.FAILED
            job.status = ProcessingJobStatus.FAILED
            job.stage = "audio_preprocessing_failed"
            job.error_message = exc.safe_message
            db.commit()
        except Exception:
            db.rollback()
            logger.exception(
                "Failed to persist preprocessing failure meeting_id=%s job_id=%s",
                meeting_id,
                job_id,
            )
        logger.warning(
            "Audio preprocessing failed meeting_id=%s job_id=%s category=%s",
            meeting_id,
            job_id,
            exc.category,
        )
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "audio_preprocessing_failed",
            exc.safe_message,
        ) from exc

    metadata = processed.metadata
    meeting.processed_audio_path = processed.path.relative_to(processed_root).as_posix()
    meeting.duration_seconds = metadata.duration_seconds
    meeting.audio_sample_rate = metadata.sample_rate
    meeting.audio_channels = metadata.channels
    meeting.audio_codec = metadata.codec_name
    job.stage = "audio_preprocessed"
    job.progress = 30
    job.error_message = None
    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        try:
            processed.path.unlink(missing_ok=True)
        except OSError:
            logger.exception(
                "Failed to clean processed audio after database failure meeting_id=%s job_id=%s",
                meeting_id,
                job_id,
            )
        try:
            meeting.status = MeetingStatus.FAILED
            job.status = ProcessingJobStatus.FAILED
            job.stage = "audio_preprocessing_failed"
            job.error_message = "Audio metadata could not be saved."
            try:
                db.commit()
            except Exception:
                db.rollback()
        except Exception:
            db.rollback()
        logger.exception(
            "Failed to save processed audio metadata meeting_id=%s job_id=%s",
            meeting_id,
            job_id,
        )
        raise APIError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "audio_preprocessing_failed",
            "Audio preprocessing could not be completed.",
        ) from exc

    logger.info(
        (
            "Audio preprocessing completed meeting_id=%s job_id=%s duration_seconds=%.3f "
            "elapsed_seconds=%.3f"
        ),
        meeting_id,
        job_id,
        metadata.duration_seconds,
        time.monotonic() - started_at,
    )

    return MeetingUploadResponse(
        meeting_id=meeting_id,
        job_id=job_id,
        status="processing",
        stage="audio_preprocessed",
        audio=AudioMetadataResponse(
            duration_seconds=metadata.duration_seconds,
            sample_rate=metadata.sample_rate,
            channels=metadata.channels,
            codec=metadata.codec_name,
        ),
    )
