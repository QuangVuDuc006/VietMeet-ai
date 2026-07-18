import asyncio
import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.core.config import Settings
from apps.api.models import (
    Meeting,
    MeetingStatus,
    ProcessingJob,
    ProcessingJobStatus,
    TranscriptSegment,
)
from services.stt.persistence import replace_transcript
from services.stt.whisper_service import (
    InvalidProcessedAudioPathError,
    SpeechToTextError,
    SpeechToTextService,
    TranscriptionTimeoutError,
    TranscriptPersistenceError,
    resolve_processed_audio_path,
)

logger = logging.getLogger(__name__)


async def transcribe_processed_meeting(
    *,
    db: Session,
    meeting: Meeting,
    job: ProcessingJob,
    settings: Settings,
    speech_to_text: SpeechToTextService,
) -> int:
    """Run validated inference without a transaction, then atomically persist its result."""

    existing_segment_count = db.scalar(
        select(func.count())
        .select_from(TranscriptSegment)
        .where(TranscriptSegment.meeting_id == meeting.id)
    )
    had_valid_transcript = bool(existing_segment_count and meeting.transcription_completed_at)
    try:
        if job.status is not ProcessingJobStatus.RUNNING or job.stage not in {
            "audio_preprocessed",
            "speech_to_text",
            "transcript_completed",
        }:
            raise InvalidProcessedAudioPathError
        if (
            not meeting.processed_audio_path
            or meeting.duration_seconds is None
            or meeting.audio_sample_rate != 16_000
            or meeting.audio_channels != 1
            or meeting.audio_codec not in {"pcm_s16le", "pcm_s16le_planar"}
        ):
            raise InvalidProcessedAudioPathError
        processed_path = resolve_processed_audio_path(
            meeting.processed_audio_path,
            settings.processed_audio_directory,
        )
        job.stage = "speech_to_text"
        job.progress = 40
        job.error_message = None
        try:
            db.commit()
        except Exception as exc:
            db.rollback()
            raise TranscriptPersistenceError from exc

        logger.info(
            "Transcription started meeting_id=%s job_id=%s model=%s",
            meeting.id,
            job.id,
            speech_to_text.model_size,
        )
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(
                    speech_to_text.transcribe,
                    processed_path,
                    meeting.duration_seconds,
                ),
                timeout=settings.whisper_timeout_seconds,
            )
        except TimeoutError as exc:
            raise TranscriptionTimeoutError from exc

        segment_count = replace_transcript(
            db,
            meeting=meeting,
            job=job,
            result=result,
            model_size=speech_to_text.model_size,
        )
        runtime = speech_to_text.runtime
        real_time_factor = (
            result.inference_seconds / result.duration_seconds if result.duration_seconds else None
        )
        logger.info(
            (
                "Transcription completed meeting_id=%s job_id=%s model=%s device=%s "
                "compute_type=%s segment_count=%s audio_duration_seconds=%.3f "
                "inference_seconds=%.3f real_time_factor=%s"
            ),
            meeting.id,
            job.id,
            speech_to_text.model_size,
            runtime.device if runtime else "unknown",
            runtime.compute_type if runtime else "unknown",
            segment_count,
            result.duration_seconds,
            result.inference_seconds,
            f"{real_time_factor:.3f}" if real_time_factor is not None else "unknown",
        )
        return segment_count
    except SpeechToTextError as exc:
        _record_transcription_failure(
            db=db,
            meeting=meeting,
            job=job,
            error=exc,
            preserve_meeting=had_valid_transcript,
        )
        logger.warning(
            "Transcription failed meeting_id=%s job_id=%s category=%s",
            meeting.id,
            job.id,
            exc.category,
        )
        raise


def _record_transcription_failure(
    *,
    db: Session,
    meeting: Meeting,
    job: ProcessingJob,
    error: SpeechToTextError,
    preserve_meeting: bool,
) -> None:
    db.rollback()
    try:
        if not preserve_meeting:
            meeting.status = MeetingStatus.FAILED
        job.status = ProcessingJobStatus.FAILED
        job.stage = "speech_to_text"
        job.error_message = f"{error.category}: {error.safe_message}"
        db.commit()
    except Exception:
        db.rollback()
        logger.exception(
            "Failed to persist transcription failure meeting_id=%s job_id=%s",
            meeting.id,
            job.id,
        )
