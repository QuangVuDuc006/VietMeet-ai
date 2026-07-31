from collections.abc import Callable

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vietmeet.api.models import (
    Meeting,
    MeetingStatus,
    ProcessingJob,
    ProcessingJobStatus,
    TranscriptSegment,
)


def make_meeting(**overrides: object) -> Meeting:
    values = {
        "original_filename": "weekly-sync.wav",
        "audio_path": "storage/uploads/weekly-sync.wav",
        **overrides,
    }
    return Meeting(**values)


def make_segment(meeting: Meeting, **overrides: object) -> TranscriptSegment:
    text = str(overrides.get("text", "Xin chào"))
    values = {
        "meeting": meeting,
        "start_time": 0.0,
        "end_time": 1.5,
        "text": text,
        "original_text": text,
        "confidence": 0.95,
        "sequence_number": 0,
        **overrides,
    }
    return TranscriptSegment(**values)


def assert_integrity_error(db_session: Session, build_record: Callable[[], object]) -> None:
    db_session.add(build_record())
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_model_defaults_are_applied_on_insert(db_session: Session) -> None:
    meeting = make_meeting()
    job = ProcessingJob(meeting=meeting, stage="queued")
    db_session.add_all([meeting, job])
    db_session.flush()

    assert meeting.language == "vi"
    assert meeting.status is MeetingStatus.PENDING
    assert meeting.created_at.tzinfo is not None
    assert meeting.updated_at.tzinfo is not None
    assert job.status is ProcessingJobStatus.PENDING
    assert job.progress == 0
    assert job.created_at.tzinfo is not None
    assert job.updated_at.tzinfo is not None


def test_relationships_and_meeting_delete_cascade(db_session: Session) -> None:
    meeting = make_meeting()
    job = ProcessingJob(meeting=meeting, stage="queued")
    segment = make_segment(meeting)
    db_session.add_all([meeting, job, segment])
    db_session.commit()

    assert job in meeting.processing_jobs
    assert segment in meeting.transcript_segments
    assert job.meeting is meeting
    assert segment.meeting is meeting

    db_session.expunge_all()
    persisted_meeting = db_session.get(Meeting, meeting.id)
    assert persisted_meeting is not None
    db_session.delete(persisted_meeting)
    db_session.commit()

    assert db_session.scalar(select(func.count()).select_from(ProcessingJob)) == 0
    assert db_session.scalar(select(func.count()).select_from(TranscriptSegment)) == 0


@pytest.mark.parametrize("progress", [-1, 101])
def test_processing_job_progress_constraint(db_session: Session, progress: int) -> None:
    meeting = make_meeting()
    db_session.add(meeting)
    db_session.flush()

    assert_integrity_error(
        db_session,
        lambda: ProcessingJob(meeting_id=meeting.id, stage="queued", progress=progress),
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [("duration_seconds", 0), ("audio_sample_rate", 0), ("audio_channels", -1)],
)
def test_audio_metadata_positive_constraints(
    db_session: Session,
    field: str,
    value: float,
) -> None:
    assert_integrity_error(db_session, lambda: make_meeting(**{field: value}))


@pytest.mark.parametrize(
    ("start_time", "end_time"),
    [(-0.1, 1.0), (0.0, -0.1), (2.0, 1.0), (1.0, 1.0)],
)
def test_transcript_timing_constraints(
    db_session: Session,
    start_time: float,
    end_time: float,
) -> None:
    meeting = make_meeting()
    db_session.add(meeting)
    db_session.flush()

    assert_integrity_error(
        db_session,
        lambda: make_segment(meeting, start_time=start_time, end_time=end_time),
    )


@pytest.mark.parametrize("confidence", [-0.01, 1.01])
def test_transcript_confidence_constraint(db_session: Session, confidence: float) -> None:
    meeting = make_meeting()
    db_session.add(meeting)
    db_session.flush()

    assert_integrity_error(
        db_session,
        lambda: make_segment(meeting, confidence=confidence),
    )


def test_transcript_meeting_sequence_is_unique(db_session: Session) -> None:
    meeting = make_meeting()
    db_session.add_all([make_segment(meeting), make_segment(meeting)])

    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize("text", ["", "   "])
def test_transcript_text_must_not_be_empty(db_session: Session, text: str) -> None:
    meeting = make_meeting()
    db_session.add(meeting)
    db_session.flush()

    assert_integrity_error(db_session, lambda: make_segment(meeting, text=text))
