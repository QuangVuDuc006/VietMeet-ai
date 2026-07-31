import logging

from sqlalchemy import delete
from sqlalchemy.orm import Session

from vietmeet.api.models import (
    Meeting,
    MeetingStatus,
    ProcessingJob,
    ProcessingJobStatus,
    TranscriptSegment,
)
from vietmeet.api.models.common import utc_now
from vietmeet.stt.whisper_service import (
    TranscriptionOutcome,
    TranscriptionResult,
    TranscriptPersistenceError,
)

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
                    original_text=segment.text,
                    confidence=segment.confidence,
                )
                for segment in result.segments
            ]
        )
        meeting.language = result.language
        meeting.language_probability = result.language_probability
        meeting.transcription_model = model_size
        meeting.transcription_completed_at = utc_now()
        meeting.status = MeetingStatus.COMPLETED
        job.status = ProcessingJobStatus.COMPLETED
        job.stage = (
            "no_speech"
            if result.outcome is TranscriptionOutcome.NO_SPEECH
            else "transcript_completed"
        )
        job.progress = 100
        job.error_code = None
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
