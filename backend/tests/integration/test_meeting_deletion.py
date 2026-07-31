import asyncio
import os
from collections.abc import Generator
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import status
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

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
from vietmeet.services import meeting_deletion


class ASGITestClient:
    def delete(self, url: str) -> httpx.Response:
        async def request() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                return await client.delete(url)

        return asyncio.run(request())


@pytest.fixture
def deletion_context(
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
    meeting_status: MeetingStatus = MeetingStatus.COMPLETED,
    job_status: ProcessingJobStatus | None = ProcessingJobStatus.COMPLETED,
    with_processed_path: bool = True,
    with_segment: bool = True,
) -> Meeting:
    meeting_id = uuid4()
    original_key = f"{uuid4()}.wav"
    meeting = Meeting(
        id=meeting_id,
        title="Weekly sync",
        original_filename="weekly-sync.wav",
        audio_path=original_key,
        processed_audio_path=(f"{meeting_id}.wav" if with_processed_path else None),
        duration_seconds=42,
        status=meeting_status,
    )
    records: list[object] = [meeting]
    if job_status is not None:
        records.append(
            ProcessingJob(
                meeting=meeting,
                status=job_status,
                stage=(
                    "transcript_completed"
                    if job_status is ProcessingJobStatus.COMPLETED
                    else "speech_to_text"
                ),
                progress=100 if job_status is ProcessingJobStatus.COMPLETED else 60,
            )
        )
    if with_segment:
        records.append(
            TranscriptSegment(
                meeting=meeting,
                sequence_number=0,
                start_time=0,
                end_time=1,
                text="Edited transcript",
                original_text="Original transcript",
                is_edited=True,
            )
        )
    session.add_all(records)
    session.commit()
    return meeting


def _write_meeting_audio(
    meeting: Meeting,
    upload_directory: Path,
    processed_directory: Path,
) -> tuple[Path, Path]:
    original = upload_directory / meeting.audio_path
    processed = processed_directory / f"{meeting.id}.wav"
    original.write_bytes(b"original")
    processed.write_bytes(b"processed")
    return original, processed


def test_delete_completed_meeting_removes_files_and_cascades_records(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, processed_directory = deletion_context
    meeting = _create_meeting(session)
    job_id = meeting.processing_jobs[0].id
    segment_id = meeting.transcript_segments[0].id
    original, processed = _write_meeting_audio(
        meeting,
        upload_directory,
        processed_directory,
    )
    temporary = processed_directory / f"{meeting.id}.processing.wav"
    temporary.write_bytes(b"partial")
    shared_marker = processed_directory / ".gitkeep"
    shared_marker.write_text("")

    response = client.delete(f"/api/v1/meetings/{meeting.id}")

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""
    assert response.headers["cache-control"] == "no-store"
    assert session.get(Meeting, meeting.id) is None
    assert session.get(ProcessingJob, job_id) is None
    assert session.get(TranscriptSegment, segment_id) is None
    assert not original.exists()
    assert not processed.exists()
    assert not temporary.exists()
    assert upload_directory.is_dir()
    assert processed_directory.is_dir()
    assert shared_marker.is_file()


def test_delete_failed_meeting_removes_unreferenced_processed_output(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, processed_directory = deletion_context
    meeting = _create_meeting(
        session,
        meeting_status=MeetingStatus.FAILED,
        job_status=ProcessingJobStatus.FAILED,
        with_processed_path=False,
        with_segment=False,
    )
    original, processed = _write_meeting_audio(
        meeting,
        upload_directory,
        processed_directory,
    )

    response = client.delete(f"/api/v1/meetings/{meeting.id}")

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert session.get(Meeting, meeting.id) is None
    assert not original.exists()
    assert not processed.exists()


@pytest.mark.parametrize(
    ("meeting_status", "job_status"),
    [
        (MeetingStatus.PENDING, ProcessingJobStatus.PENDING),
        (MeetingStatus.PROCESSING, ProcessingJobStatus.RUNNING),
    ],
)
def test_delete_rejects_active_meeting_without_removing_data(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
    meeting_status: MeetingStatus,
    job_status: ProcessingJobStatus,
) -> None:
    client, session, upload_directory, processed_directory = deletion_context
    meeting = _create_meeting(
        session,
        meeting_status=meeting_status,
        job_status=job_status,
        with_segment=False,
    )
    original, processed = _write_meeting_audio(
        meeting,
        upload_directory,
        processed_directory,
    )

    response = client.delete(f"/api/v1/meetings/{meeting.id}")

    assert response.status_code == status.HTTP_409_CONFLICT
    assert response.json()["error"]["code"] == "meeting_deletion_in_progress"
    assert session.get(Meeting, meeting.id) is not None
    assert original.is_file()
    assert processed.is_file()


def test_delete_missing_meeting_and_second_delete_return_safe_404(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, _, _ = deletion_context
    meeting = _create_meeting(
        session,
        with_processed_path=False,
        with_segment=False,
    )

    first = client.delete(f"/api/v1/meetings/{meeting.id}")
    second = client.delete(f"/api/v1/meetings/{meeting.id}")
    unknown = client.delete(f"/api/v1/meetings/{uuid4()}")

    assert first.status_code == status.HTTP_204_NO_CONTENT
    assert second.status_code == status.HTTP_404_NOT_FOUND
    assert second.json()["error"]["code"] == "meeting_not_found"
    assert unknown.status_code == status.HTTP_404_NOT_FOUND
    assert "Traceback" not in second.text


def test_missing_files_are_idempotent_cleanup(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, _, _ = deletion_context
    meeting = _create_meeting(session)

    response = client.delete(f"/api/v1/meetings/{meeting.id}")

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert session.get(Meeting, meeting.id) is None


def test_delete_accepts_safe_nested_legacy_original_reference(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, _ = deletion_context
    meeting = _create_meeting(
        session,
        meeting_status=MeetingStatus.FAILED,
        job_status=ProcessingJobStatus.FAILED,
        with_processed_path=False,
        with_segment=False,
    )
    meeting.audio_path = "e2e/missing-source.wav"
    session.commit()

    response = client.delete(f"/api/v1/meetings/{meeting.id}")

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert session.get(Meeting, meeting.id) is None
    assert not (upload_directory / meeting.audio_path).exists()


def test_delete_removes_safe_nested_legacy_original_file(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, _ = deletion_context
    meeting = _create_meeting(
        session,
        meeting_status=MeetingStatus.FAILED,
        job_status=ProcessingJobStatus.FAILED,
        with_processed_path=False,
        with_segment=False,
    )
    meeting.audio_path = f"legacy/{uuid4()}.wav"
    legacy_file = upload_directory / meeting.audio_path
    legacy_file.parent.mkdir()
    legacy_file.write_bytes(b"legacy")
    session.commit()

    response = client.delete(f"/api/v1/meetings/{meeting.id}")

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert session.get(Meeting, meeting.id) is None
    assert not legacy_file.exists()
    assert not legacy_file.parent.exists()


def test_path_traversal_is_rejected_without_deleting_outside_file_or_db(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
    tmp_path: Path,
) -> None:
    client, session, _, _ = deletion_context
    outside = tmp_path / "outside.wav"
    outside.write_bytes(b"private")
    meeting = _create_meeting(
        session,
        with_processed_path=False,
        with_segment=False,
    )
    meeting.audio_path = "../outside.wav"
    session.commit()

    response = client.delete(f"/api/v1/meetings/{meeting.id}")

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["error"]["code"] == "meeting_storage_reference_invalid"
    assert session.get(Meeting, meeting.id) is not None
    assert outside.read_bytes() == b"private"
    assert str(outside.resolve()) not in response.text
    assert "outside.wav" not in response.text


def test_absolute_path_is_rejected_without_deleting_outside_file(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
    tmp_path: Path,
) -> None:
    client, session, _, _ = deletion_context
    outside = tmp_path / "absolute.wav"
    outside.write_bytes(b"private")
    meeting = _create_meeting(
        session,
        with_processed_path=False,
        with_segment=False,
    )
    meeting.audio_path = str(outside.resolve())
    session.commit()

    response = client.delete(f"/api/v1/meetings/{meeting.id}")

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["error"]["code"] == "meeting_storage_reference_invalid"
    assert session.get(Meeting, meeting.id) is not None
    assert outside.read_bytes() == b"private"
    assert str(outside.resolve()) not in response.text


def test_symlink_escape_is_rejected_without_deleting_target(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
    tmp_path: Path,
) -> None:
    client, session, upload_directory, _ = deletion_context
    target = tmp_path / "outside.wav"
    target.write_bytes(b"private")
    meeting = _create_meeting(
        session,
        with_processed_path=False,
        with_segment=False,
    )
    link = upload_directory / meeting.audio_path
    try:
        os.symlink(target, link)
    except OSError:
        pytest.skip("Symbolic links are not available in this test environment.")

    response = client.delete(f"/api/v1/meetings/{meeting.id}")

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["error"]["code"] == "meeting_storage_reference_invalid"
    assert session.get(Meeting, meeting.id) is not None
    assert target.read_bytes() == b"private"
    assert link.is_symlink()
    assert str(target.resolve()) not in response.text


def test_delete_does_not_remove_another_meetings_files(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, processed_directory = deletion_context
    deleted = _create_meeting(session, with_segment=False)
    retained = _create_meeting(session, with_segment=False)
    deleted_original, deleted_processed = _write_meeting_audio(
        deleted,
        upload_directory,
        processed_directory,
    )
    retained_original, retained_processed = _write_meeting_audio(
        retained,
        upload_directory,
        processed_directory,
    )

    response = client.delete(f"/api/v1/meetings/{deleted.id}")

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert not deleted_original.exists()
    assert not deleted_processed.exists()
    assert retained_original.read_bytes() == b"original"
    assert retained_processed.read_bytes() == b"processed"
    assert session.get(Meeting, retained.id) is not None


def test_corrupt_processed_reference_cannot_delete_another_meetings_file(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, _, processed_directory = deletion_context
    deleted = _create_meeting(session, with_segment=False)
    retained = _create_meeting(session, with_segment=False)
    retained_processed = processed_directory / f"{retained.id}.wav"
    retained_processed.write_bytes(b"retained")
    deleted.processed_audio_path = f"{retained.id}.wav"
    session.commit()

    response = client.delete(f"/api/v1/meetings/{deleted.id}")

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["error"]["code"] == "meeting_storage_reference_invalid"
    assert retained_processed.read_bytes() == b"retained"
    assert session.get(Meeting, deleted.id) is not None
    assert session.get(Meeting, retained.id) is not None


def test_shared_original_reference_is_not_removed(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
) -> None:
    client, session, upload_directory, _ = deletion_context
    deleted = _create_meeting(
        session,
        with_processed_path=False,
        with_segment=False,
    )
    retained = _create_meeting(
        session,
        with_processed_path=False,
        with_segment=False,
    )
    retained.audio_path = deleted.audio_path
    session.commit()
    shared = upload_directory / deleted.audio_path
    shared.write_bytes(b"shared")

    response = client.delete(f"/api/v1/meetings/{deleted.id}")

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert shared.read_bytes() == b"shared"
    assert session.get(Meeting, retained.id) is not None


def test_io_failure_keeps_database_records_and_returns_safe_error(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, session, upload_directory, processed_directory = deletion_context
    meeting = _create_meeting(session)
    original, processed = _write_meeting_audio(
        meeting,
        upload_directory,
        processed_directory,
    )

    def fail_unlink(_: meeting_deletion.MeetingArtifact) -> None:
        raise meeting_deletion.MeetingArtifactDeletionError

    monkeypatch.setattr(meeting_deletion, "_unlink_artifact", fail_unlink)
    response = client.delete(f"/api/v1/meetings/{meeting.id}")

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["error"]["code"] == "meeting_storage_cleanup_failed"
    assert session.get(Meeting, meeting.id) is not None
    assert (
        session.scalar(
            select(func.count())
            .select_from(ProcessingJob)
            .where(ProcessingJob.meeting_id == meeting.id)
        )
        == 1
    )
    assert (
        session.scalar(
            select(func.count())
            .select_from(TranscriptSegment)
            .where(TranscriptSegment.meeting_id == meeting.id)
        )
        == 1
    )
    assert original.is_file()
    assert processed.is_file()
    assert str(upload_directory.resolve()) not in response.text
    assert "Traceback" not in response.text


def test_database_failure_rolls_back_meeting_delete(
    deletion_context: tuple[ASGITestClient, Session, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, session, _, _ = deletion_context
    meeting = _create_meeting(
        session,
        with_processed_path=False,
        with_segment=False,
    )
    rollback = Mock(wraps=session.rollback)
    monkeypatch.setattr(session, "rollback", rollback)
    monkeypatch.setattr(
        session,
        "commit",
        Mock(side_effect=RuntimeError("database unavailable")),
    )

    response = client.delete(f"/api/v1/meetings/{meeting.id}")

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["error"]["code"] == "meeting_deletion_failed"
    assert rollback.called
    assert session.get(Meeting, UUID(str(meeting.id))) is not None
    assert "database unavailable" not in response.text
    assert "Traceback" not in response.text
