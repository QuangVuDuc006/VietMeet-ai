import logging

from sqlalchemy import delete
from sqlalchemy.orm import Session

from apps.api.models import Meeting, ProcessingJob, TranscriptSegment
from apps.api.models.common import utc_now
from services.stt.whisper_service import TranscriptionResult, TranscriptPersistenceError

logger = logging.getLogger(__name__)


def replace_transcript(
    db: Session,
    *,
    meeting: Meeting,
    job: ProcessingJob,
    result: TranscriptionResult,
    model_size: str,
) -> int:
    """Atomically replace a meeting transcript after inference and validation are complete."""

    try:
        db.execute(delete(TranscriptSegment).where(TranscriptSegment.meeting_id == meeting.id))
        db.add_all(
            [
                TranscriptSegment(
                    meeting_id=meeting.id,
                    sequence_number=segment.sequence_number,
                    start_time=segment.start_time,
                    end_time=segment.end_time,
                    text=segment.text,
                    confidence=segment.confidence,
                )
                for segment in result.segments
            ]
        )
        meeting.language = result.language
        meeting.language_probability = result.language_probability
        meeting.transcription_model = model_size
        meeting.transcription_completed_at = utc_now()
        job.stage = "transcript_completed"
        job.progress = 70
        job.error_message = None
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception(
            "Transcript persistence failed meeting_id=%s job_id=%s",
            meeting.id,
            job.id,
        )
        raise TranscriptPersistenceError from exc
    return len(result.segments)
