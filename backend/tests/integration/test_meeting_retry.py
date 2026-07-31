import asyncio
import os
import wave
from collections.abc import Generator
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import status
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from vietmeet.api.core.config import Settings, get_settings
from vietmeet.api.core.database import get_db
from vietmeet.api.main import app
from vietmeet.api.models import (
    Meeting,
    MeetingStatus,
    ProcessingJob,
    ProcessingJobStatus,
    TranscriptSegment,
)
from vietmeet.api.routes import meetings as meeting_routes
from vietmeet.stt.job_queue import claim_next_job


class ASGITestClient:
    def post(self, url: str) -> httpx.Response:
        async def request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                return await client.post(url)

        return asyncio.run(request())

    def get(self, url: str) -> httpx.Response:
        async def request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                return await client.get(url)

        return asyncio.run(request())


@pytest.fixture
def retry_context(
    sqlite_engine: Engine,
    tmp_path: Path,
) -> Generator[tuple[ASGITestClient, Session, Path, Path], None, None]:
    session = Session(sqlite_engine, expire_on_commit=False)
    upload_directory = tmp_path / "uploads"
    processed_directory = tmp_path / "processed"
    upload_directory.mkdir()
    processed_directory.mkdir()
    settings = Settings(
        UPLOAD_DIRECTORY=upload_directory,
        PROCESSED_AUDIO_DIR=processed_directory,
    )

    def override_db() -> Generator[Session, None, None]:
        yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    yield ASGITestClient(), session, upload_directory, processed_directory
    app.dependency_overrides.clear()
    session.close()


def _create_meeting(
    session: Session,
    *,
    meeting_status: MeetingStatus = MeetingStatus.FAILED,
    job_status: ProcessingJobStatus = ProcessingJobStatus.FAILED,
    with_segment: bool = False,
    segment_is_edited: bool = False,
) -> tuple[Meeting, ProcessingJob]:
    meeting_id = uuid4()
    meeting = Meeting(
        id=meeting_id,
        title="Weekly sync",
        original_filename="weekly-sync.wav",
        audio_path=f"{uuid4()}.wav",
        processed_audio_path=f"{meeting_id}.wav",
        duration_seconds=42,
        audio_sample_rate=16_000,
        audio_channels=1,
        audio_codec="pcm_s16le",
        language_probability=0.99,
        transcription_model="small",
        status=meeting_status,
    )
    job = ProcessingJob(
        meeting=meeting,
        status=job_status,
        stage="speech_to_text",
        progress=61,
        error_code="transcription_inference_failed",
        error_message="Speech-to-text processing failed.",
    )
    records: list[object] = [meeting, job]
    if with_segment:
        records.append(
            TranscriptSegment(
                meeting=meeting,
                sequence_number=0,
                start_time=0,
                end_time=1,
                text="Edited" if segment_is_edited else "Partial",
                original_text="Original" if segment_is_edited else "Partial",
                is_edited=segment_is_edited,
            )
        )
    session.add_all(records)
    session.commit()
    return meeting, job


def _write_original(meeting: Meeting, upload_directory: Path) -> Path:
    original = upload_directory / meeting.audio_path
    original.write_bytes(b"validated-original-audio")
    return original


def _write_canonical_wav(path: Path) -> None:
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(16_000)
        writer.writeframes(b"\x00\x00" * 160)


def _jobs_for_meeting(session: Session, meeting_id: UUID) -> list[ProcessingJob]:
    return list(
        session.scalars(
            select(ProcessingJob)
            .where(ProcessingJob.meeting_id == meeting_id)
            .order_by(ProcessingJob.created_at, ProcessingJob.id)
        )
    )


def test_retry_failed_meeting_creates_fresh_queued_job_and_resets_state(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, _ = retry_context
    meeting, failed_job = _create_meeting(session)
    original = _write_original(meeting, upload_directory)

    response = client.post(f"/api/v1/meetings/{meeting.id}/retry")

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["location"] == f"/api/v1/jobs/{response.json()['job_id']}"
    assert response.json() == {
        "meeting_id": str(meeting.id),
        "job_id": response.json()["job_id"],
        "status": "pending",
        "stage": "queued",
        "progress": 0,
    }
    session.expire_all()
    retried = session.get(Meeting, meeting.id)
    assert retried is not None
    assert retried.status is MeetingStatus.PENDING
    assert retried.processed_audio_path is None
    assert retried.audio_sample_rate is None
    assert retried.audio_channels is None
    assert retried.audio_codec is None
    assert retried.language_probability is None
    assert retried.transcription_model is None
    assert retried.transcription_completed_at is None
    assert original.is_file()

    jobs = _jobs_for_meeting(session, meeting.id)
    assert len(jobs) == 2
    old_job = next(job for job in jobs if job.id == failed_job.id)
    new_job = next(job for job in jobs if job.id != failed_job.id)
    assert old_job.status is ProcessingJobStatus.FAILED
    assert old_job.error_code == "transcription_inference_failed"
    assert new_job.status is ProcessingJobStatus.PENDING
    assert new_job.stage == "queued"
    assert new_job.progress == 0
    assert new_job.error_code is None
    assert new_job.error_message is None


def test_retry_missing_meeting_returns_safe_404(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, _, _, _ = retry_context

    response = client.post(f"/api/v1/meetings/{uuid4()}/retry")

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["error"]["code"] == "meeting_not_found"
    assert "Traceback" not in response.text


@pytest.mark.parametrize(
    ("meeting_status", "job_status"),
    [
        (MeetingStatus.PENDING, ProcessingJobStatus.PENDING),
        (MeetingStatus.PROCESSING, ProcessingJobStatus.RUNNING),
        (MeetingStatus.COMPLETED, ProcessingJobStatus.COMPLETED),
    ],
)
def test_retry_rejects_non_failed_or_active_meeting(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
    meeting_status: MeetingStatus,
    job_status: ProcessingJobStatus,
) -> None:
    client, session, upload_directory, _ = retry_context
    meeting, _ = _create_meeting(
        session,
        meeting_status=meeting_status,
        job_status=job_status,
    )
    _write_original(meeting, upload_directory)

    response = client.post(f"/api/v1/meetings/{meeting.id}/retry")

    assert response.status_code == status.HTTP_409_CONFLICT
    assert len(_jobs_for_meeting(session, meeting.id)) == 1


def test_double_retry_creates_only_one_active_job(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, _ = retry_context
    meeting, _ = _create_meeting(session)
    _write_original(meeting, upload_directory)

    first = client.post(f"/api/v1/meetings/{meeting.id}/retry")
    second = client.post(f"/api/v1/meetings/{meeting.id}/retry")

    assert first.status_code == status.HTTP_202_ACCEPTED
    assert second.status_code == status.HTTP_409_CONFLICT
    assert second.json()["error"]["code"] == "meeting_retry_in_progress"
    active_job_count = session.scalar(
        select(func.count())
        .select_from(ProcessingJob)
        .where(
            ProcessingJob.meeting_id == meeting.id,
            ProcessingJob.status.in_((ProcessingJobStatus.PENDING, ProcessingJobStatus.RUNNING)),
        )
    )
    assert active_job_count == 1


def test_retry_requires_present_nonempty_original_audio(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, _ = retry_context
    missing, _ = _create_meeting(session)
    empty, _ = _create_meeting(session)
    (upload_directory / empty.audio_path).touch()

    missing_response = client.post(f"/api/v1/meetings/{missing.id}/retry")
    empty_response = client.post(f"/api/v1/meetings/{empty.id}/retry")

    assert missing_response.status_code == status.HTTP_409_CONFLICT
    assert empty_response.status_code == status.HTTP_409_CONFLICT
    assert missing_response.json()["error"]["code"] == "meeting_original_audio_unavailable"
    assert empty_response.json()["error"]["code"] == "meeting_original_audio_unavailable"


def test_retry_rejects_unsafe_original_path_without_exposing_it(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
    tmp_path: Path,
) -> None:
    client, session, _, _ = retry_context
    meeting, _ = _create_meeting(session)
    outside = tmp_path / "private.wav"
    outside.write_bytes(b"private")
    meeting.audio_path = "../private.wav"
    session.commit()

    response = client.post(f"/api/v1/meetings/{meeting.id}/retry")

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["error"]["code"] == "meeting_storage_reference_invalid"
    assert outside.read_bytes() == b"private"
    assert str(outside.resolve()) not in response.text
    assert "private.wav" not in response.text


def test_retry_rejects_invalid_processed_reference_without_deleting_outside_file(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
    tmp_path: Path,
) -> None:
    client, session, upload_directory, _ = retry_context
    meeting, _ = _create_meeting(session)
    _write_original(meeting, upload_directory)
    outside = tmp_path / "private.wav"
    outside.write_bytes(b"private")
    meeting.processed_audio_path = "../private.wav"
    session.commit()

    response = client.post(f"/api/v1/meetings/{meeting.id}/retry")

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["error"]["code"] == "meeting_storage_reference_invalid"
    assert outside.read_bytes() == b"private"
    assert str(outside.resolve()) not in response.text


def test_retry_rejects_original_symlink_escape(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
    tmp_path: Path,
) -> None:
    client, session, upload_directory, _ = retry_context
    meeting, _ = _create_meeting(session)
    outside = tmp_path / "private.wav"
    outside.write_bytes(b"private")
    link = upload_directory / meeting.audio_path
    try:
        os.symlink(outside, link)
    except OSError:
        pytest.skip("Symbolic links are not available in this test environment.")

    response = client.post(f"/api/v1/meetings/{meeting.id}/retry")

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["error"]["code"] == "meeting_storage_reference_invalid"
    assert outside.read_bytes() == b"private"


def test_retry_deletes_unedited_partial_transcript_and_derived_audio(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, processed_directory = retry_context
    meeting, _ = _create_meeting(session, with_segment=True)
    original = _write_original(meeting, upload_directory)
    processed = processed_directory / f"{meeting.id}.wav"
    temporary = processed_directory / f"{meeting.id}.processing.wav"
    processed.write_bytes(b"possibly-corrupt")
    temporary.write_bytes(b"partial")

    response = client.post(f"/api/v1/meetings/{meeting.id}/retry")

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert original.is_file()
    assert not processed.exists()
    assert not temporary.exists()
    assert (
        session.scalar(
            select(func.count())
            .select_from(TranscriptSegment)
            .where(TranscriptSegment.meeting_id == meeting.id)
        )
        == 0
    )


def test_retry_keeps_a_verified_canonical_processed_wav(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, processed_directory = retry_context
    meeting, _ = _create_meeting(session)
    _write_original(meeting, upload_directory)
    processed = processed_directory / f"{meeting.id}.wav"
    _write_canonical_wav(processed)
    temporary = processed_directory / f"{meeting.id}.processing.wav"
    temporary.write_bytes(b"partial")

    response = client.post(f"/api/v1/meetings/{meeting.id}/retry")

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert processed.is_file()
    assert not temporary.exists()
    session.expire_all()
    retried = session.get(Meeting, meeting.id)
    assert retried is not None
    assert retried.processed_audio_path == f"{meeting.id}.wav"
    assert retried.audio_sample_rate == 16_000
    assert retried.audio_channels == 1
    assert retried.audio_codec == "pcm_s16le"


def test_retry_rejects_edited_partial_transcript_without_cleanup(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, processed_directory = retry_context
    meeting, _ = _create_meeting(
        session,
        with_segment=True,
        segment_is_edited=True,
    )
    _write_original(meeting, upload_directory)
    processed = processed_directory / f"{meeting.id}.wav"
    processed.write_bytes(b"processed")

    response = client.post(f"/api/v1/meetings/{meeting.id}/retry")

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json()["error"]["code"] == "meeting_retry_edited_transcript"
    assert processed.is_file()
    assert len(_jobs_for_meeting(session, meeting.id)) == 1
    assert len(meeting.transcript_segments) == 1


def test_missing_processed_artifacts_are_idempotent_cleanup(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, _ = retry_context
    meeting, _ = _create_meeting(session)
    _write_original(meeting, upload_directory)

    response = client.post(f"/api/v1/meetings/{meeting.id}/retry")

    assert response.status_code == status.HTTP_202_ACCEPTED


def test_retry_does_not_remove_another_meetings_files(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, processed_directory = retry_context
    retried, _ = _create_meeting(session)
    retained, _ = _create_meeting(session)
    _write_original(retried, upload_directory)
    retained_original = _write_original(retained, upload_directory)
    retained_processed = processed_directory / f"{retained.id}.wav"
    retained_processed.write_bytes(b"retained")

    response = client.post(f"/api/v1/meetings/{retried.id}/retry")

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert retained_original.read_bytes() == b"validated-original-audio"
    assert retained_processed.read_bytes() == b"retained"


def test_retry_preserves_a_processed_file_referenced_by_another_meeting(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, processed_directory = retry_context
    retried, _ = _create_meeting(session)
    retained, _ = _create_meeting(session)
    _write_original(retried, upload_directory)
    retained.processed_audio_path = f"{retried.id}.wav"
    session.commit()
    shared_processed = processed_directory / f"{retried.id}.wav"
    shared_processed.write_bytes(b"shared")

    response = client.post(f"/api/v1/meetings/{retried.id}/retry")

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert shared_processed.read_bytes() == b"shared"
    assert session.get(Meeting, retained.id) is not None


def test_cleanup_failure_preserves_failed_database_state(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, session, upload_directory, _ = retry_context
    meeting, failed_job = _create_meeting(session, with_segment=True)
    original = _write_original(meeting, upload_directory)

    monkeypatch.setattr(
        meeting_routes,
        "delete_retry_artifacts",
        Mock(side_effect=meeting_routes.MeetingRetryArtifactCleanupError),
    )
    response = client.post(f"/api/v1/meetings/{meeting.id}/retry")

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["error"]["code"] == "meeting_retry_cleanup_failed"
    session.expire_all()
    retained = session.get(Meeting, meeting.id)
    assert retained is not None and retained.status is MeetingStatus.FAILED
    assert session.get(ProcessingJob, failed_job.id) is not None
    assert len(_jobs_for_meeting(session, meeting.id)) == 1
    assert len(retained.transcript_segments) == 1
    assert original.is_file()
    assert str(upload_directory.resolve()) not in response.text


def test_enqueue_failure_rolls_back_database_state(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, session, upload_directory, _ = retry_context
    meeting, failed_job = _create_meeting(session, with_segment=True)
    _write_original(meeting, upload_directory)
    rollback = Mock(wraps=session.rollback)
    monkeypatch.setattr(session, "rollback", rollback)
    monkeypatch.setattr(
        session,
        "commit",
        Mock(side_effect=RuntimeError("database unavailable")),
    )

    response = client.post(f"/api/v1/meetings/{meeting.id}/retry")

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["error"]["code"] == "meeting_retry_failed"
    assert rollback.called
    retained = session.get(Meeting, meeting.id)
    assert retained is not None and retained.status is MeetingStatus.FAILED
    assert session.get(ProcessingJob, failed_job.id) is not None
    assert len(_jobs_for_meeting(session, meeting.id)) == 1
    assert len(retained.transcript_segments) == 1
    assert "database unavailable" not in response.text
    assert "Traceback" not in response.text


def test_retry_job_is_claimable_and_polling_tracks_new_job(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
    sqlite_engine: Engine,
) -> None:
    client, session, upload_directory, _ = retry_context
    meeting, failed_job = _create_meeting(session)
    _write_original(meeting, upload_directory)

    retry_response = client.post(f"/api/v1/meetings/{meeting.id}/retry")
    retry_job_id = UUID(retry_response.json()["job_id"])
    poll_pending = client.get(f"/api/v1/jobs/{retry_job_id}")
    factory = sessionmaker(bind=sqlite_engine, class_=Session, expire_on_commit=False)
    claimed_id = claim_next_job(factory)
    session.expire_all()
    poll_running = client.get(f"/api/v1/jobs/{retry_job_id}")

    assert retry_job_id != failed_job.id
    assert poll_pending.json()["status"] == "pending"
    assert poll_pending.headers["retry-after"] == "1"
    assert claimed_id == retry_job_id
    assert poll_running.json()["status"] == "running"
    assert poll_running.json()["stage"] == "audio_preprocessing"
    assert poll_running.json()["progress"] == 10
    assert session.get(ProcessingJob, failed_job.id).status is ProcessingJobStatus.FAILED  # type: ignore[union-attr]


def test_meeting_list_reflects_new_retry_job_without_old_error(
    retry_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, _ = retry_context
    meeting, _ = _create_meeting(session, with_segment=True)
    _write_original(meeting, upload_directory)

    retry_response = client.post(f"/api/v1/meetings/{meeting.id}/retry")
    list_response = client.get("/api/v1/meetings")
    retried_summary = next(item for item in list_response.json() if item["id"] == str(meeting.id))

    assert retry_response.status_code == status.HTTP_202_ACCEPTED
    assert retried_summary["status"] == "pending"
    assert retried_summary["current_stage"] == "queued"
    assert retried_summary["progress"] == 0
    assert retried_summary["error_code"] is None
    assert retried_summary["error_message"] is None
    assert retried_summary["segment_count"] == 0
