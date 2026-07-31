from unittest.mock import Mock

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vietmeet.api.models import Meeting, ProcessingJob, TranscriptSegment
from vietmeet.stt.persistence import replace_transcript
from vietmeet.stt.whisper_service import (
    TranscriptionResult,
    TranscriptPersistenceError,
    TranscriptSegmentResult,
)


def result(*texts: str) -> TranscriptionResult:
    return TranscriptionResult(
        language="vi",
        language_probability=0.9,
        duration_seconds=float(len(texts)),
        segments=[
            TranscriptSegmentResult(index, float(index), float(index + 1), text)
            for index, text in enumerate(texts)
        ],
        inference_seconds=0.1,
    )


def meeting_and_job(db_session: Session) -> tuple[Meeting, ProcessingJob]:
    meeting = Meeting(
        original_filename="meeting.wav",
        audio_path="meeting.wav",
        processed_audio_path="meeting.wav",
    )
    job = ProcessingJob(meeting=meeting, stage="speech_to_text", progress=40)
    db_session.add_all([meeting, job])
    db_session.commit()
    return meeting, job


def test_rerun_replaces_segments_instead_of_appending(db_session: Session) -> None:
    meeting, job = meeting_and_job(db_session)
    replace_transcript(
        db_session, meeting=meeting, job=job, result=result("old"), model_size="small"
    )
    replace_transcript(
        db_session,
        meeting=meeting,
        job=job,
        result=result("new one", "new two"),
        model_size="small",
    )

    segments = db_session.scalars(
        select(TranscriptSegment).order_by(TranscriptSegment.sequence_number)
    ).all()
    assert [segment.text for segment in segments] == ["new one", "new two"]
    assert [segment.original_text for segment in segments] == ["new one", "new two"]
    assert all(segment.is_edited is False for segment in segments)
    assert all(segment.updated_at is not None for segment in segments)
    assert db_session.scalar(select(func.count()).select_from(TranscriptSegment)) == 2


def test_failed_rerun_rolls_back_and_preserves_previous_transcript(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    meeting, job = meeting_and_job(db_session)
    replace_transcript(
        db_session, meeting=meeting, job=job, result=result("valid old"), model_size="small"
    )
    real_commit = db_session.commit
    monkeypatch.setattr(db_session, "commit", Mock(side_effect=RuntimeError))

    with pytest.raises(TranscriptPersistenceError):
        replace_transcript(
            db_session,
            meeting=meeting,
            job=job,
            result=result("invalid replacement"),
            model_size="small",
        )

    monkeypatch.setattr(db_session, "commit", real_commit)
    assert db_session.scalars(select(TranscriptSegment)).one().text == "valid old"
